"""The agents registry is the definition home for the `agent` catalog kind.

The text-based tests below assert shape, not behaviour, and are cheap
documentation of intent — but a `substring in sql` check is satisfiable by a
comment as much as by real DDL, so it cannot fail for the reason it exists to
catch (e.g. `-- UNIQUE (namespace, name, version)` commented out would still
pass). The live-database tests are the ones that can actually fail: they
mirror test_migration_038_catalog_gate_policy.py's approach of applying the
migration SQL directly to a live connection (rather than via
_apply_migrations, which the ledger only runs once per database ever) and
asserting on stored behaviour — constraint enforcement and NULL round-tripping.
"""
from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

MIGRATION = Path(__file__).parents[1] / "migrations" / "042_agents_registry.sql"

_CONCEPT_COLUMNS = [
    "prompt",
    "params",
    "model_binding",
    "skills",
    "output_contract",
    "execution_environment",
]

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


def test_every_agent_concept_has_its_own_column():
    """Tolerant of column-alignment reformatting (the style
    031_intake_tasks.sql uses) — matches leading whitespace of any width
    rather than exactly four spaces and a trailing space, so a reformat can't
    silently turn this into a false "missing column" report. Still a text
    check (see module docstring); test_unset_concept_column_round_trips_as_null_not_empty_object
    below independently proves model_binding exists and is nullable against a
    real table, which a text match cannot."""
    sql = MIGRATION.read_text()
    for column in _CONCEPT_COLUMNS:
        assert re.search(rf"\n\s+{re.escape(column)}\b", sql), f"missing column: {column}"


def test_identity_is_unique_per_namespace_name_version():
    """`[namespace/]name@version` is the design's reference grammar. Uniqueness
    on anything narrower would make two namespaces unable to hold the same
    agent name — the thing namespace exists to permit."""
    sql = MIGRATION.read_text()
    assert "UNIQUE (namespace, name, version)" in sql


def test_derived_from_records_provenance():
    """Slice 2 derives rows from three older homes. Without provenance on the
    row, a later reader cannot tell a derived row from a hand-authored one, and
    the legacy-vocabulary removal has no way to find what it may drop."""
    sql = MIGRATION.read_text()
    assert "derived_from" in sql


# ---------------------------------------------------------------------------
# Live-database tests. These are the checks that can actually fail if the
# UNIQUE constraint or a concept column's nullability regresses — a text
# match against the SQL file cannot tell a live constraint from a commented
# one out.
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def pool(migration_schema_pool):
    # migration_schema_pool (context-service/tests/conftest.py) pins every
    # connection this test acquires to a throwaway, per-test Postgres schema
    # — never `public` — so CREATE TABLE IF NOT EXISTS below always builds
    # `agents` fresh from this run's committed SQL, and nothing this test
    # does can touch real rows in the shared database.
    yield migration_schema_pool


async def _run_migration(pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_MIGRATION_SQL)


# No row cleanup fixture: every test's `agents` table lives in its own
# throwaway schema (see the `pool` fixture above), which migration_schema_pool
# drops in full at teardown. A per-row DELETE keyed on the test-* prefix would
# be redundant at best; at worst, for a test that never calls _run_migration
# (e.g. the text-only tests below), it would fail with UndefinedTableError
# against a schema where `agents` was never created.


@pytest.mark.asyncio
async def test_unique_constraint_rejects_duplicate_namespace_name_version(pool):
    await _run_migration(pool)
    name = f"test-agents-registry-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO agents (namespace, name, version) VALUES ('local', $1, 1)", name
        )
        with pytest.raises(asyncpg.exceptions.UniqueViolationError):
            await conn.execute(
                "INSERT INTO agents (namespace, name, version) VALUES ('local', $1, 1)", name
            )


@pytest.mark.asyncio
async def test_same_name_coexists_across_namespaces(pool):
    await _run_migration(pool)
    name = f"test-agents-registry-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO agents (namespace, name, version) VALUES ('local', $1, 1)", name
        )
        # Must not raise — namespace exists precisely to permit this.
        await conn.execute(
            "INSERT INTO agents (namespace, name, version) VALUES ('acme', $1, 1)", name
        )
        stored = await conn.fetch(
            "SELECT namespace FROM agents WHERE name = $1 ORDER BY namespace", name
        )
    assert [row["namespace"] for row in stored] == ["acme", "local"]


@pytest.mark.asyncio
async def test_namespace_defaults_to_local(pool):
    await _run_migration(pool)
    name = f"test-agents-registry-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        stored = await conn.fetchval(
            "INSERT INTO agents (name, version) VALUES ($1, 1) RETURNING namespace", name
        )
    assert stored == "local"


@pytest.mark.asyncio
async def test_unset_concept_column_round_trips_as_null_not_empty_object(pool):
    """A stray DEFAULT '{}}' landing on model_binding later must break this
    test — the derivation in a later task depends on telling "no source
    declared this" (NULL) apart from "declared, and empty" ({})."""
    await _run_migration(pool)
    name = f"test-agents-registry-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        stored = await conn.fetchval(
            "INSERT INTO agents (name, version) VALUES ($1, 1) RETURNING model_binding", name
        )
    assert stored is None
