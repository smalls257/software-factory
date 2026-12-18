"""Migration 043 retires the stale gemma value on agent_scoring_profiles'
reviewer row — catalog_nodes.reviewer already wins the merge in
factory/nodes/_shared.py:resolve_model_binding, so the profile row's model
was inert, not active. See the module docstring in
test_migration_042_agents_registry.py for why this file pairs a cheap
text-shape check with a live-database check: a `substring in sql` assertion
cannot tell an UPDATE that matched a row from one whose WHERE clause matched
nothing — exactly the silent no-op this migration exists to end.
"""
from __future__ import annotations

import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

MIGRATION = Path(__file__).parents[1] / "migrations" / "043_reviewer_model_alignment.sql"

DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)

EXPECTED_MODEL = "qwen/qwen3.6-35b-a3b"

_MIGRATION_SQL = MIGRATION.read_text() if MIGRATION.is_file() else ""


def test_migration_file_exists():
    assert MIGRATION.is_file()


def test_targets_reviewer_role_only():
    """A cheap shape check — the live test below is the one that proves the
    UPDATE actually matches a row; this just rules out an obviously wrong
    WHERE clause (e.g. no WHERE at all, which would touch every role). Strips
    comment lines first: catalog_nodes is named in the header's explanation
    of why the profile row was inert, which is correct prose, not a
    statement this migration must not contain SQL against."""
    statements = "\n".join(
        line for line in MIGRATION.read_text().splitlines() if not line.strip().startswith("--")
    )
    assert "WHERE role = 'reviewer'" in statements
    assert "catalog_nodes" not in statements, "this migration must not touch catalog_nodes"


# ---------------------------------------------------------------------------
# Live-database test. Applies the migration SQL directly to a live connection
# (mirrors test_migration_042_agents_registry.py / test_migration_038's
# approach) and reads the stored value back — the only way to catch a WHERE
# clause that silently matches zero rows.
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def pool():
    """Restores the reviewer binding on the way out.

    These tests apply a *superseded* migration to the live database — 047
    repointed every profile off the LM Studio slug 043 writes, onto the
    llama.cpp id the model host actually serves. Without this restore the
    suite leaves the running stack bound to a model id that 404s, so a green
    test run would break the very pipeline it is meant to protect. The
    snapshot is taken before any test touches the row rather than hardcoded,
    so this stays correct through the next supersede as well.
    """
    p = await asyncpg.create_pool(DB_URL)
    async with p.acquire() as conn:
        # Migration 050 renamed this role, so a current database no longer has the row.
        created = await conn.fetchval(
            "INSERT INTO agent_scoring_profiles (role, display_name) VALUES ('reviewer', 'Reviewer') "
            "ON CONFLICT DO NOTHING RETURNING role"
        )
        original = await conn.fetchval(
            "SELECT model FROM agent_scoring_profiles WHERE role = 'reviewer'"
        )
    try:
        yield p
    finally:
        async with p.acquire() as conn:
            await conn.execute(
                "UPDATE agent_scoring_profiles SET model = $1 WHERE role = 'reviewer'",
                original,
            )
            await conn.execute("DELETE FROM agent_scoring_profiles WHERE role = $1", created)
        await p.close()


async def _run_migration(pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_MIGRATION_SQL)


@pytest.mark.asyncio
async def test_reviewer_model_is_qwen_after_migration(pool):
    """Forces the row to a deliberately-wrong sentinel first, so this test
    proves the migration's own UPDATE performs the alignment — it cannot pass
    merely because the database already happened to hold the qwen value from
    a prior run or from production state."""
    async with pool.acquire() as conn:
        row_exists = await conn.fetchval(
            "UPDATE agent_scoring_profiles SET model = 'test-sentinel/not-a-real-model' "
            "WHERE role = 'reviewer' RETURNING role"
        )
    assert row_exists == "reviewer", "fixture assumption broken: no reviewer row to align"

    async with pool.acquire() as conn:
        result = await conn.execute(_MIGRATION_SQL)
    # asyncpg execute() returns a command tag like "UPDATE 1" for the final
    # statement — assert the UPDATE actually matched a row, not just that the
    # migration ran without error. A WHERE clause matching nothing would
    # still leave this test green if we only checked for absence of error.
    assert result == "UPDATE 1", f"expected exactly one row updated, got: {result}"

    async with pool.acquire() as conn:
        stored = await conn.fetchval(
            "SELECT model FROM agent_scoring_profiles WHERE role = 'reviewer'"
        )
    assert stored == EXPECTED_MODEL


@pytest.mark.asyncio
async def test_migration_is_idempotent(pool):
    await _run_migration(pool)
    async with pool.acquire() as conn:
        first = await conn.fetchval(
            "SELECT model FROM agent_scoring_profiles WHERE role = 'reviewer'"
        )
    await _run_migration(pool)
    async with pool.acquire() as conn:
        second = await conn.fetchval(
            "SELECT model FROM agent_scoring_profiles WHERE role = 'reviewer'"
        )
    assert first == second == EXPECTED_MODEL
