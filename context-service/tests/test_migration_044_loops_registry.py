"""The loops registry is the definition tier for the `loop` composition-core
kind — a graph plus params/outputs/repeat_config, with no project and no
schedule bound to it, so adopting one (Task A2's pins) cannot mutate it.

The text-based tests below assert shape, not behaviour, and are cheap
documentation of intent — but a `substring in sql` check is satisfiable by a
comment as much as by real DDL. The live-database tests are the ones that can
actually fail: they apply the migration SQL directly to a live connection
(mirroring test_migration_042_agents_registry.py's approach) and assert on
stored behaviour — constraint enforcement and NULL round-tripping.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

MIGRATION = Path(__file__).parents[1] / "migrations" / "044_loops_registry.sql"

DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)

_MIGRATION_SQL = MIGRATION.read_text() if MIGRATION.is_file() else ""


def test_migration_file_exists():
    assert MIGRATION.is_file()


def test_namespace_is_not_null_with_a_local_default():
    """An inherited constraint from the composition-core design: every registry
    table carries namespace from day 1, so adding multi-tenancy later is not a
    backfill of every row in production."""
    sql = MIGRATION.read_text()
    assert "namespace TEXT NOT NULL DEFAULT 'local'" in sql


def test_loops_unique_on_namespace_and_name():
    sql = MIGRATION.read_text()
    assert "UNIQUE (namespace, name)" in sql


def test_loop_versions_unique_on_loop_id_and_version():
    sql = MIGRATION.read_text()
    assert "UNIQUE (loop_id, version)" in sql


def test_repeat_config_has_no_default():
    """NULL means "this Loop runs once"; an object means "it may repeat". A
    DEFAULT '{}' would erase that distinction — the same one that folds
    lifecycle and loop_template into one noun. A stray default landing here
    later must break this text check as well as the live round-trip test
    below."""
    sql = MIGRATION.read_text()
    assert "repeat_config" in sql
    assert "repeat_config JSONB DEFAULT" not in sql
    assert "repeat_config JSONB NOT NULL" not in sql


# ---------------------------------------------------------------------------
# Live-database tests. These are the checks that can actually fail if a
# UNIQUE constraint or repeat_config's nullability regresses — a text match
# against the SQL file cannot tell a live constraint from a commented one out.
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def pool(migration_schema_pool):
    # migration_schema_pool (context-service/tests/conftest.py) pins every
    # connection this test acquires to a throwaway, per-test Postgres schema
    # — never `public` — so CREATE TABLE IF NOT EXISTS below always builds
    # `loops`/`loop_versions` fresh from this run's committed SQL, and
    # nothing this test does can touch real rows in the shared database.
    yield migration_schema_pool


async def _run_migration(pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_MIGRATION_SQL)


# No row cleanup fixture: every test's `loops`/`loop_versions` live in their
# own throwaway schema (see the `pool` fixture above), which
# migration_schema_pool drops in full at teardown. A per-row DELETE keyed on
# the test-* prefix would be redundant at best; at worst, for a test that
# never calls _run_migration (e.g. the text-only tests below), it would fail
# with UndefinedTableError against a schema where `loops` was never created.


@pytest.mark.asyncio
async def test_namespace_defaults_to_local(pool):
    await _run_migration(pool)
    name = f"test-loops-registry-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        stored = await conn.fetchval(
            "INSERT INTO loops (name) VALUES ($1) RETURNING namespace", name
        )
    assert stored == "local"


@pytest.mark.asyncio
async def test_unique_constraint_rejects_duplicate_namespace_name(pool):
    await _run_migration(pool)
    name = f"test-loops-registry-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO loops (namespace, name) VALUES ('local', $1)", name)
        with pytest.raises(asyncpg.exceptions.UniqueViolationError):
            await conn.execute("INSERT INTO loops (namespace, name) VALUES ('local', $1)", name)


@pytest.mark.asyncio
async def test_same_name_coexists_across_namespaces(pool):
    await _run_migration(pool)
    name = f"test-loops-registry-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO loops (namespace, name) VALUES ('local', $1)", name)
        # Must not raise — namespace exists precisely to permit this.
        await conn.execute("INSERT INTO loops (namespace, name) VALUES ('acme', $1)", name)
        stored = await conn.fetch(
            "SELECT namespace FROM loops WHERE name = $1 ORDER BY namespace", name
        )
    assert [row["namespace"] for row in stored] == ["acme", "local"]


@pytest.mark.asyncio
async def test_unique_constraint_rejects_duplicate_loop_version(pool):
    await _run_migration(pool)
    name = f"test-loops-registry-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        loop_id = await conn.fetchval(
            "INSERT INTO loops (name) VALUES ($1) RETURNING id", name
        )
        await conn.execute(
            "INSERT INTO loop_versions (loop_id, version, graph, content_hash) "
            "VALUES ($1, 1, '{}', 'hash-a')",
            loop_id,
        )
        with pytest.raises(asyncpg.exceptions.UniqueViolationError):
            await conn.execute(
                "INSERT INTO loop_versions (loop_id, version, graph, content_hash) "
                "VALUES ($1, 1, '{}', 'hash-b')",
                loop_id,
            )


@pytest.mark.asyncio
async def test_repeat_config_round_trips_null_not_empty_object(pool):
    """A stray DEFAULT '{}' landing on repeat_config later must break this
    test — the run-once/may-repeat distinction depends on telling "no repeat
    config" (NULL) apart from "repeats, with empty config" ({})."""
    await _run_migration(pool)
    name = f"test-loops-registry-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        loop_id = await conn.fetchval(
            "INSERT INTO loops (name) VALUES ($1) RETURNING id", name
        )
        stored = await conn.fetchval(
            "INSERT INTO loop_versions (loop_id, version, graph, content_hash) "
            "VALUES ($1, 1, '{}', 'hash-c') RETURNING repeat_config",
            loop_id,
        )
    assert stored is None
