"""Migration 047 repoints the local provider registry from the LM Studio
server (port 1234, slug-style model ids) to the llama.cpp server that
replaced it (port 8081, file-derived ids with empty aliases).

Three checks matter here and none of them is "the SQL ran":

1. The endpoint rewrite must be **port-only**. Migration 034 deliberately
   removed the personal-rig hostname from committed seed data and made the
   registry the authoritative seam; a literal URL in 047 would quietly undo
   that. A text assertion is the right tool for this one — it is a statement
   about what the file may contain, not about what a row ends up holding.

2. The UPDATEs must actually match rows. `substring in sql` cannot tell an
   UPDATE that changed something from one whose WHERE clause matched nothing,
   which is why the live tests below force a known-stale state first and read
   the result back — the same discipline as 043's test.

3. The one-shot marker must hold. 047 exists partly because unconditional
   UPDATEs revert operator registry edits on every service restart, so a test
   that only proves the first application would miss the whole point.
"""
from __future__ import annotations
import re

import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

MIGRATION = Path(__file__).parents[1] / "migrations" / "047_llama_cpp_provider_repoint.sql"

DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)

MARKER = "047_llama_cpp_provider_repoint"
LLAMA_MODEL = "Qwen3.6-35B-A3B-Q6_K"
STALE_SLUG = "qwen/qwen3.6-35b-a3b"

_MIGRATION_SQL = MIGRATION.read_text() if MIGRATION.is_file() else ""


def test_migration_file_exists():
    assert MIGRATION.is_file()


def test_rewrites_the_port_without_hardcoding_a_host():
    """034's neutrality rule, enforced. The migration may name the port it is
    moving off and onto; it may not name anyone's model box."""
    statements = "\n".join(
        line for line in _MIGRATION_SQL.splitlines() if not line.strip().startswith("--")
    )
    assert "regexp_replace(base_url" in statements
    assert ":8081" in statements
    assert not re.search(r"https?://(?!localhost|host\.docker\.internal|model-host)[a-z0-9.-]+\.[a-z]{2,}", statements)
    assert "localhost" not in statements


@pytest_asyncio.fixture
async def pool():
    """Snapshots and restores the whole local-llama row.

    conftest's `guard_protected_provider_rows` fails the session if a test
    leaves this row mutated, and it is right to: the running pipeline reads
    the registry live, so a test that clobbers the endpoint to reach an
    assertion and walks away has broken production to prove a point. Restoring
    the snapshot — base_url, env_vars and available_models together, since
    this migration writes all three — is what makes the destructive setup
    below legitimate.
    """
    p = await asyncpg.create_pool(DB_URL)
    async with p.acquire() as conn:
        original = await conn.fetchrow(
            "SELECT base_url, env_vars, available_models FROM providers WHERE id = 'local-llama'"
        )
    try:
        yield p
    finally:
        async with p.acquire() as conn:
            await conn.execute(
                "UPDATE providers SET base_url = $1, env_vars = $2::jsonb, "
                "available_models = $3::jsonb WHERE id = 'local-llama'",
                original["base_url"],
                original["env_vars"],
                original["available_models"],
            )
        await p.close()


async def _reapply(conn) -> None:
    """Clears the one-shot marker so the body runs. Every live test below
    needs this; the marker is exactly what stops a second application."""
    await conn.execute("DELETE FROM migration_markers WHERE migration = $1", MARKER)
    await conn.execute(_MIGRATION_SQL)


@pytest.mark.asyncio
async def test_repoints_the_endpoint_port_preserving_the_host(pool):
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE providers SET base_url = 'http://example.invalid:1234', "
            "env_vars = env_vars || '{\"OPENAI_BASE_URL\": \"http://example.invalid:1234/v1\"}'::jsonb "
            "WHERE id = 'local-llama'"
        )
        await _reapply(conn)
        row = await conn.fetchrow(
            "SELECT base_url, env_vars->>'OPENAI_BASE_URL' AS obu "
            "FROM providers WHERE id = 'local-llama'"
        )
    assert row["base_url"] == "http://example.invalid:8081"
    assert row["obu"] == "http://example.invalid:8081/v1"


@pytest.mark.asyncio
async def test_retires_the_stale_slug_on_both_sides_of_the_merge(pool):
    """catalog_nodes is the side that wins at runtime (see 043). Repointing
    only agent_scoring_profiles would leave the registry looking correct and
    the pipeline still calling a model id that does not exist."""
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE agent_scoring_profiles SET model = $1 WHERE role = 'coder'", STALE_SLUG
        )
        await conn.execute(
            "UPDATE catalog_nodes SET defaults = jsonb_set(defaults, '{model}', to_jsonb($1::text)) "
            "WHERE defaults->>'model' = $2",
            STALE_SLUG,
            LLAMA_MODEL,
        )
        await _reapply(conn)

        assert (
            await conn.fetchval(
                "SELECT model FROM agent_scoring_profiles WHERE role = 'coder'"
            )
            == LLAMA_MODEL
        )
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM catalog_nodes WHERE defaults->>'model' = $1", STALE_SLUG
            )
            == 0
        )


@pytest.mark.asyncio
async def test_catalogues_only_ids_the_router_serves(pool):
    async with pool.acquire() as conn:
        await _reapply(conn)
        ids = await conn.fetchval(
            "SELECT array_agg(elem->>'id') FROM providers, "
            "jsonb_array_elements(available_models) AS elem WHERE id = 'local-llama'"
        )
    assert LLAMA_MODEL in ids
    assert not [model_id for model_id in ids if "/" in model_id], (
        "slug-style ids are LM Studio's; llama.cpp exposes empty aliases so only "
        "file-derived ids resolve"
    )


@pytest.mark.asyncio
async def test_marker_makes_the_body_one_shot(pool):
    """The hazard 047 was written against: _apply_migrations re-executes every
    file on every startup, so an unguarded body would overwrite an operator's
    registry-set endpoint each time the service restarts."""
    async with pool.acquire() as conn:
        await _reapply(conn)
        await conn.execute(
            "UPDATE providers SET base_url = 'http://operator-set.invalid:9999' "
            "WHERE id = 'local-llama'"
        )
        await conn.execute(_MIGRATION_SQL)
        unchanged = await conn.fetchval(
            "SELECT base_url FROM providers WHERE id = 'local-llama'"
        )
    assert unchanged == "http://operator-set.invalid:9999"
