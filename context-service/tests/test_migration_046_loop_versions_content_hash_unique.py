"""Migration 046 closes the race Task A3's review flagged: publish_loop_version's
old dedupe path (SELECT existing → SELECT MAX(version)+1 → INSERT) had a
read-then-write window with no database-level backstop. This constraint is
what makes "identical content never gets two version numbers" true even
under concurrent publishes, which the brief's own motivating case (a CI loop
republishing the same Loop on every run) makes normal traffic rather than an
edge case.

Follows test_migration_045_pins.py's approach: apply the migration SQL
directly to a live connection and assert on stored behaviour (constraint
enforcement), not just a text match against the file.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

LOOPS_MIGRATION = Path(__file__).parents[1] / "migrations" / "044_loops_registry.sql"
MIGRATION = Path(__file__).parents[1] / "migrations" / "046_loop_versions_content_hash_unique.sql"

DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)

_LOOPS_MIGRATION_SQL = LOOPS_MIGRATION.read_text() if LOOPS_MIGRATION.is_file() else ""
_MIGRATION_SQL = MIGRATION.read_text() if MIGRATION.is_file() else ""


def test_migration_file_exists():
    assert MIGRATION.is_file()


def test_constraint_is_unique_on_loop_id_and_content_hash():
    sql = MIGRATION.read_text()
    assert "UNIQUE (loop_id, content_hash)" in sql


def test_migration_does_not_edit_044():
    """Migration 044 is already applied to the live database — this task adds
    a new migration rather than touching an already-shipped one."""
    sql = LOOPS_MIGRATION.read_text()
    assert "UNIQUE (loop_id, content_hash)" not in sql


# ---------------------------------------------------------------------------
# Live-database tests.
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DB_URL)
    yield p
    await p.close()


async def _run_migration(pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_LOOPS_MIGRATION_SQL)
        await conn.execute(_MIGRATION_SQL)


@pytest_asyncio.fixture(autouse=True)
async def clean(pool):
    yield
    async with pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM loop_versions WHERE loop_id IN (SELECT id FROM loops WHERE name LIKE 'test-046-%')"
        )
        await conn.execute("DELETE FROM loops WHERE name LIKE 'test-046-%'")


async def _make_loop(conn, label: str) -> uuid.UUID:
    return await conn.fetchval(
        "INSERT INTO loops (name) VALUES ($1) RETURNING id", f"test-046-{label}"
    )


@pytest.mark.asyncio
async def test_unique_constraint_rejects_duplicate_loop_id_and_content_hash(pool):
    await _run_migration(pool)
    content_hash = f"test-046-hash-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        loop_id = await _make_loop(conn, uuid.uuid4().hex[:8])
        await conn.execute(
            "INSERT INTO loop_versions (loop_id, version, content_hash) VALUES ($1, 1, $2)",
            loop_id, content_hash,
        )
        with pytest.raises(asyncpg.exceptions.UniqueViolationError):
            await conn.execute(
                "INSERT INTO loop_versions (loop_id, version, content_hash) VALUES ($1, 2, $2)",
                loop_id, content_hash,
            )


@pytest.mark.asyncio
async def test_same_content_hash_across_different_loops_is_allowed(pool):
    """The constraint is scoped to (loop_id, content_hash), not content_hash
    alone — two unrelated Loops publishing byte-identical graphs must not
    collide with each other."""
    await _run_migration(pool)
    content_hash = f"test-046-hash-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        loop_a = await _make_loop(conn, f"a-{uuid.uuid4().hex[:8]}")
        loop_b = await _make_loop(conn, f"b-{uuid.uuid4().hex[:8]}")
        await conn.execute(
            "INSERT INTO loop_versions (loop_id, version, content_hash) VALUES ($1, 1, $2)",
            loop_a, content_hash,
        )
        # Must not raise.
        await conn.execute(
            "INSERT INTO loop_versions (loop_id, version, content_hash) VALUES ($1, 1, $2)",
            loop_b, content_hash,
        )


@pytest.mark.asyncio
async def test_migration_is_idempotent_when_reapplied(pool):
    """The live-database migration tests apply this file directly and
    repeatedly (see module docstring) — the DO block's catalog check must
    make a second application a no-op, not a duplicate-constraint error."""
    await _run_migration(pool)
    async with pool.acquire() as conn:
        await conn.execute(_MIGRATION_SQL)  # must not raise
