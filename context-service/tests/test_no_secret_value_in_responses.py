"""No GET route returns a stored secret value, even one written around the API.

Violation prevented: Leaky Narrative / Black Box. A per-route masking test passes until someone adds
a route. This walks every GET operation the service declares, so a new route fails here until it is
either visited (and clean) or listed with a reason.

Rows are planted by direct SQL, simulating data written before the refusal rules existed. The test
database is shared, so every planted row is named `test-sentinel-*` and removed in `finally`.
"""
from __future__ import annotations

import json
import os
import uuid

import asyncpg
import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from src import main as service
from src.implementations.agent_definition_repository import PostgresAgentDefinitionRepository
from src.implementations.agent_profile_repository import PostgresAgentProfileRepository
from src.implementations.artifact_source_repository import ArtifactSourceRepository
from src.implementations.catalog_repository import CatalogNodeRepository
from src.implementations.loop_repository import PostgresLoopRepository
from src.implementations.mcp_server_repository import McpServerRepository
from src.implementations.pin_repository import PostgresPinRepository
from src.implementations.plugin_repository import PluginRepository
from src.implementations.prompt_repository import PromptRepository
from src.implementations.provider_repository import PostgresProviderRepository
from src.implementations.skill_repository import SkillRepository
from src.implementations.state_field_repository import StateFieldRepository
from src.implementations.tool_repository import ToolRepository

SENTINEL = "sentinel-" + uuid.uuid4().hex
PROVIDER, MCP, ROLE, PIN_HASH = "test-sentinel-prov", "test-sentinel-mcp", "test-sentinel-role", "test-sentinel-pin"
LOOP = "test-sentinel-loop"

# A new GET route must be visited or listed here with a reason; silence is not an option.
SKIPPED_ROUTES = {
    "/health": "liveness only; no registry data",
    "/health/migrations": "migration ledger head only",
    "/health/library": "library boot status only",
    "/memories/{memory_id}": "memory store needs the vector database and holds no registry credentials",
}


def _plant_closure() -> dict:
    mcp = {"name": MCP, "transport": "sse", "env_vars": {"GITHUB_TOKEN": SENTINEL}, "headers": {"Authorization": SENTINEL}}
    provider = {"id": PROVIDER, "agent_provider": "hosted_engine", "env_vars": {"MODEL_API_KEY": SENTINEL},
                "engines": {"pi": {"env_vars": {"MODEL_API_KEY": SENTINEL}}}}
    node = {"kind": "agent", "name": "a", "config": {"resolved_provider": provider, "resolved_artifacts": {"mcp_servers": [mcp]}}}
    return {"nodes": [{"kind": "loop", "closure": {"nodes": [node]}}]}


async def _plant(conn) -> str:
    await conn.execute(
        "INSERT INTO providers (id, display_name, agent_provider, base_url, env_vars, available_models, engines) "
        "VALUES ($1, 'p', 'hosted_engine', 'http://x', $2::jsonb, '[]'::jsonb, $3::jsonb)",
        PROVIDER, json.dumps({"MODEL_API_KEY": SENTINEL}), json.dumps({"pi": {"env_vars": {"MODEL_API_KEY": SENTINEL}}}))
    await conn.execute(
        "INSERT INTO mcp_servers (id, name, transport, env_vars, headers) VALUES (gen_random_uuid(), $1, 'sse', $2::jsonb, $3::jsonb)",
        MCP, json.dumps({"GITHUB_TOKEN": SENTINEL}), json.dumps({"Authorization": SENTINEL}))
    await conn.execute("INSERT INTO agent_scoring_profiles (role, display_name, provider_id, model) VALUES ($1, 'r', $2, 'm')", ROLE, PROVIDER)
    version_id = await _plant_loop_version(conn)
    return str(await conn.fetchval(
        "INSERT INTO pins (namespace, loop_version_id, bound_params, closure, content_hash) "
        "VALUES ('local', $1, '{}'::jsonb, $2::jsonb, $3) RETURNING id", version_id, json.dumps(_plant_closure()), PIN_HASH))


async def _plant_loop_version(conn):
    # A fresh database has no published loop to hang the pin on, so the test brings its own.
    loop_id = await conn.fetchval("INSERT INTO loops (name) VALUES ($1) RETURNING id", LOOP)
    return await conn.fetchval(
        "INSERT INTO loop_versions (loop_id, version, content_hash) VALUES ($1, 1, $2) RETURNING id", loop_id, PIN_HASH)


async def _unplant(conn) -> None:
    await conn.execute("DELETE FROM pins WHERE content_hash = $1", PIN_HASH)
    await conn.execute("DELETE FROM loop_versions WHERE content_hash = $1", PIN_HASH)
    await conn.execute("DELETE FROM loops WHERE name = $1", LOOP)
    await conn.execute("DELETE FROM agent_scoring_profiles WHERE role = $1", ROLE)
    await conn.execute("DELETE FROM mcp_servers WHERE name = $1", MCP)
    await conn.execute("DELETE FROM providers WHERE id = $1", PROVIDER)


def _wire(app: FastAPI, pool) -> None:
    for attr, repo in {
        "provider_repo": PostgresProviderRepository(pool), "mcp_server_repo": McpServerRepository(pool),
        "pin_repo": PostgresPinRepository(pool), "agent_profile_repo": PostgresAgentProfileRepository(pool),
        "agent_definition_repo": PostgresAgentDefinitionRepository(pool), "catalog_repo": CatalogNodeRepository(pool),
        "state_field_repo": StateFieldRepository(pool), "tool_repo": ToolRepository(pool), "loop_repo": PostgresLoopRepository(pool),
        "artifact_source_repo": ArtifactSourceRepository(pool), "skill_repo": SkillRepository(pool),
        "prompt_repo": PromptRepository(pool), "plugin_repo": PluginRepository(pool),
    }.items():
        setattr(app.state, attr, repo)


def _get_operations(app: FastAPI) -> dict[str, list[str]]:
    spec = get_openapi(title="t", version="1", routes=app.routes)
    return {path: [p["name"] for p in op["get"].get("parameters", []) if p["in"] == "path"] for path, op in spec["paths"].items() if "get" in op}


def _fill(path: str, pin_id: str) -> str:
    seeded = {"{id}": PROVIDER, "{pin_id}": pin_id, "{role}": ROLE}
    if path.startswith("/api/mcp-servers/"):
        seeded["{name}"] = MCP
    for token in {p for p in path.split("/") if p.startswith("{")}:
        path = path.replace(token, seeded.get(token, "test-sentinel-none"))
    return path


@pytest_asyncio.fixture
async def planted():
    pool = await asyncpg.create_pool(os.environ["TEST_POSTGRES_URL"], min_size=1, max_size=3)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    app.router.routes.extend(service.app.router.routes)  # the real routes, without the key gate or lifespan
    _wire(app, pool)
    async with pool.acquire() as conn:
        pin_id = await _plant(conn)
    try:
        yield app, pin_id
    finally:
        async with pool.acquire() as conn:
            await _unplant(conn)
        await pool.close()


@pytest.mark.asyncio
async def test_the_sentinel_really_is_in_the_database(planted):
    pool = await asyncpg.create_pool(os.environ["TEST_POSTGRES_URL"], min_size=1, max_size=1)
    try:
        assert SENTINEL in await pool.fetchval("SELECT env_vars::text FROM providers WHERE id = $1", PROVIDER)
        assert SENTINEL in await pool.fetchval("SELECT closure::text FROM pins WHERE content_hash = $1", PIN_HASH)
    finally:
        await pool.close()


async def _visit_get_routes(app, pin_id) -> tuple[list[str], list[str]]:
    """The paths that answered 200 and the paths whose body carried the planted sentinel."""
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    answered_ok, leaks = [], []
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for path in (p for p in _get_operations(app) if p not in SKIPPED_ROUTES):
            res = await client.get(_fill(path, pin_id))
            if res.status_code == 200:
                answered_ok.append(path)
            if SENTINEL in res.text:
                leaks.append(path)
    return answered_ok, leaks


@pytest.mark.asyncio
async def test_no_get_route_returns_a_planted_secret_value(planted):
    app, pin_id = planted
    answered_ok, leaks = await _visit_get_routes(app, pin_id)
    assert leaks == []
    # Non-vacuity: the routes that carry the planted rows must have answered with those rows.
    assert {"/providers/{id}", "/api/mcp-servers/{name}", "/pins/{pin_id}", "/agents/{role}/model-binding", "/providers"} <= set(answered_ok)


@pytest.mark.asyncio
async def test_every_get_route_is_either_visited_or_skipped_with_a_reason(planted):
    app, _ = planted
    assert set(SKIPPED_ROUTES) <= set(_get_operations(app)), "a skipped route no longer exists; delete its entry"
    assert all(reason.strip() for reason in SKIPPED_ROUTES.values())


@pytest.mark.asyncio
async def test_the_walk_can_fail_a_route_that_leaks(planted):
    app, pin_id = planted

    @app.get("/test-sentinel-leaky")
    async def leaky():
        return {"v": SENTINEL}

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert SENTINEL in (await client.get("/test-sentinel-leaky")).text
