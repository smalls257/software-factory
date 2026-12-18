"""The pins table is the execution tier of the composition core: loop version
+ bound params + every transitive ref resolved to an exact version, hashed.

The text-based tests below assert shape, not behaviour, and are cheap
documentation of intent — but a `substring in sql` check is satisfiable by a
comment as much as by real DDL, so it cannot fail for the reason it exists to
catch. The live-database tests are the ones that can actually fail: they
mirror test_migration_042_agents_registry.py's approach of applying the
migration SQL directly to a live connection (rather than via
_apply_migrations, which the ledger only runs once per database ever) and
asserting on stored behaviour — constraint enforcement, JSONB round-tripping,
and (critically) the absence of updated_at.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

MIGRATION = Path(__file__).parents[1] / "migrations" / "045_pins.sql"
LOOPS_MIGRATION = Path(__file__).parents[1] / "migrations" / "044_loops_registry.sql"

DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)

_MIGRATION_SQL = MIGRATION.read_text() if MIGRATION.is_file() else ""
# loop_version_id carries a real FK (see migration header) — every live test
# needs a genuine loop_versions row to point at, not an arbitrary UUID.
_LOOPS_MIGRATION_SQL = LOOPS_MIGRATION.read_text() if LOOPS_MIGRATION.is_file() else ""


def test_migration_file_exists():
    assert MIGRATION.is_file()


def test_namespace_is_not_null_with_a_local_default():
    """An inherited constraint from the composition-core design: every registry
    table carries namespace from day 1, so adding multi-tenancy later is not a
    backfill of every row in production."""
    sql = MIGRATION.read_text()
    assert "namespace TEXT NOT NULL DEFAULT 'local'" in sql


def test_content_hash_is_unique():
    """Re-pinning identical content must return the existing pin rather than
    creating a content-identical twin."""
    sql = MIGRATION.read_text()
    assert "UNIQUE (content_hash)" in sql


def test_bound_params_and_closure_have_no_default():
    """Absent and empty are different facts throughout this codebase. A
    DEFAULT would silently convert 'resolution never ran' into 'resolved to
    nothing'."""
    sql = MIGRATION.read_text()
    assert "bound_params JSONB DEFAULT" not in sql
    assert "closure JSONB DEFAULT" not in sql


def test_migration_declares_no_updated_at_column():
    """Text-level guard alongside the live-database assertion below: a pin
    that can be updated is not a pin. Matches only a column declaration (the
    identifier followed by a type), not prose in a header comment explaining
    why the column is absent — a naive whole-file substring check would trip
    on its own explanatory comment."""
    sql = MIGRATION.read_text()
    assert not re.search(r"\n\s+updated_at\s+TIMESTAMPTZ", sql)


# ---------------------------------------------------------------------------
# Live-database tests. These are the checks that can actually fail if the
# UNIQUE constraint, JSONB round-tripping, or the absence of updated_at
# regresses — a text match against the SQL file cannot tell a live constraint
# from a commented one out.
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def pool(migration_schema_pool):
    # migration_schema_pool (context-service/tests/conftest.py) pins every
    # connection this test acquires to a throwaway, per-test Postgres schema
    # — never `public` — so CREATE TABLE IF NOT EXISTS below always builds
    # `loops`/`loop_versions`/`pins` fresh from this run's committed SQL, and
    # nothing this test does can touch real rows in the shared database.
    yield migration_schema_pool


async def _run_migration(pool) -> None:
    async with pool.acquire() as conn:
        # loop_version_id carries a real FK — the schema starts empty, so
        # loop_versions (and its parent, loops) must exist before pins does.
        await conn.execute(_LOOPS_MIGRATION_SQL)
        await conn.execute(_MIGRATION_SQL)


async def _make_loop_version(conn, label: str) -> uuid.UUID:
    """A pin without a real loop_versions row would be a pin to a definition
    that does not exist — the FK enforces that, so tests need a genuine row."""
    loop_id = await conn.fetchval(
        "INSERT INTO loops (name) VALUES ($1) RETURNING id", f"test-pins-loop-{label}"
    )
    return await conn.fetchval(
        "INSERT INTO loop_versions (loop_id, version, content_hash) "
        "VALUES ($1, 1, $2) RETURNING id",
        loop_id,
        f"test-pins-loopversion-{label}",
    )


# No row cleanup fixture: every test's `loops`/`loop_versions`/`pins` live
# in their own throwaway schema (see the `pool` fixture above), which
# migration_schema_pool drops in full at teardown. A per-row DELETE keyed on
# the test-* prefix would be redundant at best; at worst, for a test that
# never calls _run_migration (e.g. the text-only tests below), it would fail
# with UndefinedTableError against a schema where `pins` was never created.


@pytest.mark.asyncio
async def test_unique_constraint_rejects_duplicate_content_hash(pool):
    await _run_migration(pool)
    content_hash = f"test-pins-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        loop_version_id = await _make_loop_version(conn, uuid.uuid4().hex[:8])
        await conn.execute(
            "INSERT INTO pins (loop_version_id, content_hash) VALUES ($1, $2)",
            loop_version_id,
            content_hash,
        )
        with pytest.raises(asyncpg.exceptions.UniqueViolationError):
            await conn.execute(
                "INSERT INTO pins (loop_version_id, content_hash) VALUES ($1, $2)",
                loop_version_id,
                content_hash,
            )


@pytest.mark.asyncio
async def test_closure_round_trips_nested_jsonb_intact(pool):
    await _run_migration(pool)
    content_hash = f"test-pins-{uuid.uuid4().hex[:8]}"
    closure = {
        "nodes": {
            "coder": {"agent": "coder@3", "params": {"model": "local-llama"}},
            "reviewer": {"agent": "reviewer@1", "refs": ["coder"]},
        },
        "resolved_at_version": 7,
    }
    async with pool.acquire() as conn:
        loop_version_id = await _make_loop_version(conn, uuid.uuid4().hex[:8])
        stored = await conn.fetchval(
            "INSERT INTO pins (loop_version_id, closure, content_hash) "
            "VALUES ($1, $2::jsonb, $3) RETURNING closure",
            loop_version_id,
            json.dumps(closure),
            content_hash,
        )
    assert json.loads(stored) == closure


@pytest.mark.asyncio
async def test_namespace_defaults_to_local(pool):
    await _run_migration(pool)
    content_hash = f"test-pins-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        loop_version_id = await _make_loop_version(conn, uuid.uuid4().hex[:8])
        stored = await conn.fetchval(
            "INSERT INTO pins (loop_version_id, content_hash) VALUES ($1, $2) "
            "RETURNING namespace",
            loop_version_id,
            content_hash,
        )
    assert stored == "local"


@pytest.mark.asyncio
async def test_loop_version_id_foreign_key_rejects_unknown_version(pool):
    """A pin with no matching loop_versions row would be a pin to a
    definition that does not exist — the FK is what makes that impossible."""
    await _run_migration(pool)
    content_hash = f"test-pins-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        with pytest.raises(asyncpg.exceptions.ForeignKeyViolationError):
            await conn.execute(
                "INSERT INTO pins (loop_version_id, content_hash) VALUES ($1, $2)",
                uuid.uuid4(),
                content_hash,
            )


@pytest.mark.asyncio
async def test_no_updated_at_column_exists(pool):
    """The whole tier's value is immutability, and the cheapest way to lose it
    is someone adding updated_at out of habit while copying another
    migration. A pin that can be updated is not a pin."""
    await _run_migration(pool)
    async with pool.acquire() as conn:
        # information_schema.columns is a catalog-wide view, not scoped by
        # search_path the way an unqualified table name is — a bare
        # table_name='pins' filter would also match `pins` tables in every
        # other test's own throwaway schema and, before schema isolation,
        # silently match `public.pins` too. Scoping to current_schema()
        # (the throwaway schema this connection's search_path resolves
        # first) is what makes this assertion actually about the migration
        # this test just ran, not about any pins table anywhere.
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name='pins' "
            "AND column_name='updated_at'"
        )
    assert rows == []
