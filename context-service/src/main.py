"""
Context Service — Phase 1

Provides:
  POST /context/compile  — compile context for an agent invocation
  POST /extract          — extract memories from a completed agent run
  POST /memories         — create a memory
  GET  /memories/{id}    — get a memory
  POST /memories/search  — semantic memory search
  DELETE /memories/{id}  — delete a memory
  GET  /health           — service health
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware
from qdrant_client import AsyncQdrantClient

from .config import settings
from .security.api_key import ApiKeyAuthMiddleware
from .core.compiler import ContextCompiler
from .core.extraction import ExtractionOrchestrator
from .core.memory_curator import MemoryCuratorService
from .core.scoring import ScoringEngine
from .core.budget import TokenBudgetAllocator
from .implementations.agent_definition_repository import PostgresAgentDefinitionRepository
from .implementations.agent_profile_repository import PostgresAgentProfileRepository
from .implementations.embedder import LlamaCppEmbedder
from .implementations.extractor import LlamaCppExtractor
from .implementations.graphiti_store import GraphitiStore, build_graphiti
from .implementations.provider_auth_probe import HttpProviderAuthProbe
from .implementations.provider_repository import PostgresProviderRepository
from .implementations.qdrant import QdrantVectorStore
from .implementations.repository import PostgresMemoryRepository
from .implementations.artifact_source_repository import ArtifactSourceRepository
from .implementations.catalog_repository import CatalogNodeRepository
from .implementations.plugin_repository import PluginRepository
from .implementations.prompt_repository import PromptRepository
from .implementations.skill_repository import SkillRepository
from .implementations.state_field_repository import StateFieldRepository
from .implementations.tool_repository import ToolRepository
from .implementations.mcp_server_repository import McpServerRepository
from .seed_catalog import seed_catalog
from .library_boot import boot_library_for_app
from .seed_providers import seed_providers
from .router_registration import register_routers
from .implementations.loop_repository import PostgresLoopRepository
from .implementations.pin_repository import PostgresPinRepository

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting context-service...")

    pool = await asyncpg.create_pool(
        settings.postgres_url.replace("postgresql://", "postgres://"),
        min_size=2,
        max_size=10,
    )
    app.state.migrations_applied = await _apply_migrations(pool)

    catalog_repo = CatalogNodeRepository(pool)
    state_field_repo = StateFieldRepository(pool)
    tool_repo = ToolRepository(pool)
    mcp_server_repo = McpServerRepository(pool)
    await seed_catalog(catalog_repo, state_field_repo, tool_repo, mcp_server_repo)

    qdrant_client = AsyncQdrantClient(url=settings.qdrant_url)
    vector_store = QdrantVectorStore(qdrant_client)
    await vector_store.ensure_collection()

    embedder = LlamaCppEmbedder(
        base_url=settings.llama_cpp_url,
        model=settings.llama_cpp_embed_model,
    )
    extractor = LlamaCppExtractor(
        base_url=settings.llama_cpp_url,
        model=settings.llama_cpp_chat_model,
        max_memories=settings.extraction_max_memories,
    )
    memory_repo = PostgresMemoryRepository(pool)
    provider_repo = PostgresProviderRepository(pool)
    await seed_providers(provider_repo)
    provider_auth_probe = HttpProviderAuthProbe(bridge_token=settings.host_cli_bridge_token)
    agent_profile_repo = PostgresAgentProfileRepository(pool)
    agent_definition_repo = PostgresAgentDefinitionRepository(pool)

    graphiti_store: GraphitiStore | None = None
    try:
        graphiti_instance = build_graphiti()
        graphiti_store = GraphitiStore(graphiti_instance)
        await graphiti_store.initialize()
        logger.info("Graphiti knowledge graph ready (FalkorDB: %s)", settings.falkordb_url)
    except Exception as e:
        logger.warning("Graphiti unavailable — graph features disabled: %s", e)

    scoring_engine = ScoringEngine()
    budget_allocator = TokenBudgetAllocator()

    compiler = ContextCompiler(
        vector_store=vector_store,
        embedder=embedder,
        memory_repo=memory_repo,
        default_search_k=settings.default_search_k,
        graphiti_store=graphiti_store,
        scoring_engine=scoring_engine,
        budget_allocator=budget_allocator,
    )
    extraction_orchestrator = ExtractionOrchestrator(
        extractor=extractor,
        vector_store=vector_store,
        embedder=embedder,
        memory_repo=memory_repo,
        graphiti_store=graphiti_store,
    )

    app.state.settings = settings
    app.state.db_pool = pool
    app.state.qdrant_client = qdrant_client
    app.state.vector_store = vector_store
    app.state.embedder = embedder
    app.state.extractor = extractor
    app.state.memory_repo = memory_repo
    app.state.memory_curator = MemoryCuratorService(
        memory_repo=memory_repo,
        vector_store=vector_store,
        embedder=embedder,
    )
    app.state.provider_repo = provider_repo
    app.state.provider_auth_probe = provider_auth_probe
    app.state.agent_profile_repo = agent_profile_repo
    app.state.agent_definition_repo = agent_definition_repo
    app.state.catalog_repo = catalog_repo
    app.state.state_field_repo = state_field_repo
    app.state.tool_repo = tool_repo
    app.state.mcp_server_repo = mcp_server_repo
    app.state.loop_repo = PostgresLoopRepository(pool)
    app.state.pin_repo = PostgresPinRepository(pool)
    app.state.artifact_source_repo = ArtifactSourceRepository(pool)
    app.state.skill_repo = SkillRepository(pool)
    app.state.prompt_repo = PromptRepository(pool)
    app.state.plugin_repo = PluginRepository(pool)
    app.state.library_status = await boot_library_for_app(app)
    app.state.graphiti_store = graphiti_store
    app.state.compiler = compiler
    app.state.extraction_orchestrator = extraction_orchestrator

    logger.info("Context service ready. Qdrant: %s | Postgres: %s",
                settings.qdrant_url, settings.postgres_url)

    yield

    logger.info("Shutting down context-service...")
    if graphiti_store:
        await graphiti_store.close()
    await provider_auth_probe.aclose()
    await embedder.aclose()
    await pool.close()
    await qdrant_client.close()


async def _apply_migrations(pool: asyncpg.Pool) -> int:
    """Apply pending SQL migrations exactly once, recording each in a ledger.

    Supersedes the boot-race reconciliation where every *.sql re-ran on every
    boot — a Silent Fallback: the runner never told you a migration had already
    happened, it just re-executed and trusted IF NOT EXISTS to paper over it,
    silently reverting operator/CLI edits. The ledger is consulted BEFORE
    applying: an already-recorded migration is skipped, so edits survive
    restarts. Returns the count of recorded migrations (the ledger head).
    """
    migrations_dir = Path(__file__).parent.parent / "migrations"
    if not migrations_dir.exists():
        return 0
    async with pool.acquire() as conn:
        await _ensure_ledger(conn)
        await _seed_ledger_from_shared_table(conn, migrations_dir)
        for sql_file in sorted(migrations_dir.glob("*.sql")):
            if await _migration_applied(conn, sql_file.name):
                logger.info("Skipping already-applied migration: %s", sql_file.name)
                continue
            logger.info("Applying migration: %s", sql_file.name)
            await _apply_and_record(conn, sql_file)
        return await conn.fetchval("SELECT count(*) FROM context_schema_migrations")


async def _ensure_ledger(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS context_schema_migrations (
            version    TEXT PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


async def _seed_ledger_from_shared_table(conn: asyncpg.Connection, migrations_dir: Path) -> None:
    # context-service and the orchestrator once shared one database table for
    # migration bookkeeping, with different primary-key types (TEXT vs INT) and
    # different version formats. Whichever service created the table won its
    # schema; the other hard-errored on every read/write against a column type
    # it did not expect (operator does not exist: integer = text) rather than
    # silently reading a foreign ledger. context_schema_migrations replaces that
    # coupling. This only runs while our own ledger is still empty — a real
    # one-shot, not a per-boot re-read of the legacy table.
    if not await _seed_is_needed(conn):
        return
    owned_versions = [f.name for f in sorted(migrations_dir.glob("*.sql"))]
    seeded_rows = await conn.fetch(
        """
        INSERT INTO context_schema_migrations (version)
        SELECT version::text FROM schema_migrations
        WHERE version::text = ANY($1::text[])
        ON CONFLICT DO NOTHING
        RETURNING version
        """,
        owned_versions,
    )
    if seeded_rows:
        logger.info(
            "Seeded context_schema_migrations from legacy schema_migrations: %d row(s)",
            len(seeded_rows),
        )


async def _seed_is_needed(conn: asyncpg.Connection) -> bool:
    # A non-empty ledger means either a prior seed already ran or normal
    # migrations have since been recorded — either way, re-reading the legacy
    # table again would be a live coupling to a table this service does not
    # own, not a one-shot bootstrap.
    already_recorded = await conn.fetchval("SELECT EXISTS (SELECT 1 FROM context_schema_migrations)")
    if already_recorded:
        return False
    return bool(await conn.fetchval("SELECT to_regclass('public.schema_migrations') IS NOT NULL"))


async def _migration_applied(conn: asyncpg.Connection, version: str) -> bool:
    return await conn.fetchval(
        "SELECT EXISTS (SELECT 1 FROM context_schema_migrations WHERE version = $1)", version
    )


async def _apply_and_record(conn: asyncpg.Connection, sql_file: Path) -> None:
    sql = sql_file.read_text()
    # Apply and record must commit atomically: a crash between them would re-run a
    # recorded (possibly non-idempotent) migration on next boot. Do not split them.
    async with conn.transaction():
        await conn.execute(sql)
        await conn.execute(
            "INSERT INTO context_schema_migrations (version) VALUES ($1)", sql_file.name
        )


app = FastAPI(
    title="Context Service",
    description="Unified context compilation, memory management, and learning for the Software Factory",
    version="1.0.0",
    lifespan=lifespan,
)

# Default-deny caller gate (machine key or Studio operator), mirroring the orchestrator FallbackPolicy.
# No CORS: Studio reaches this service through its same-origin proxy, so no cross-origin browser call is
# ever legitimate. TrustedHost is added last so it runs first and refuses a rebinding Host before auth.
app.add_middleware(
    ApiKeyAuthMiddleware,
    expected_key=settings.context_service_api_key,
    operator_networks=settings.operator_network_list(),
    allowed_origins=settings.allowed_origin_list(),
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_host_list())

register_routers(app)
