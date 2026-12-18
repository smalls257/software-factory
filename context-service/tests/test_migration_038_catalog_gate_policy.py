"""Migration 038 adds catalog_nodes.gate_policy (tracker #49, context-service layer).

Mirrors test_migration_035_provider_model_context_window.py's approach: the
migration SQL is executed directly against a live connection rather than via
_apply_migrations, because src/main.py's context_schema_migrations ledger
(20f6b183) runs each migrations/*.sql file at most once per database ever —
a second call in the same suite run would be a silent no-op and prove
nothing. Running the SQL text directly lets this file exercise the
migration's own idempotency (apply twice, assert no error, assert schema
unchanged) independent of that ledger bookkeeping.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)

_MIGRATION_SQL = (
    Path(__file__).parent.parent / "migrations" / "038_catalog_gate_policy.sql"
).read_text()


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DB_URL)
    yield p
    await p.close()


async def _run_migration(pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_MIGRATION_SQL)


async def _insert_node(pool, gate_policy) -> str:
    node_id = uuid.uuid4()
    name = f"test-gate-policy-{node_id.hex[:8]}"
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO catalog_nodes (id, name, node_type, gate_policy)
            VALUES ($1, $2, 'gate', $3)
            """,
            node_id, name, gate_policy,
        )
    return name


@pytest_asyncio.fixture(autouse=True)
async def clean(pool):
    yield
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM catalog_nodes WHERE name LIKE 'test-gate-policy-%'")


@pytest.mark.asyncio
async def test_migration_is_idempotent_when_applied_twice(pool):
    await _run_migration(pool)
    await _run_migration(pool)  # must not raise — column/constraint already present


@pytest.mark.asyncio
async def test_column_defaults_to_null_not_a_policy(pool):
    await _run_migration(pool)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO catalog_nodes (name, node_type) VALUES ($1, 'gate') RETURNING gate_policy",
            f"test-gate-policy-default-{uuid.uuid4().hex[:8]}",
        )
    assert row["gate_policy"] is None


@pytest.mark.asyncio
async def test_accepts_each_declared_policy_value(pool):
    await _run_migration(pool)
    for policy in ("fail_open", "fail_closed", "route_to_human"):
        name = await _insert_node(pool, policy)
        async with pool.acquire() as conn:
            stored = await conn.fetchval(
                "SELECT gate_policy FROM catalog_nodes WHERE name = $1", name
            )
        assert stored == policy


@pytest.mark.asyncio
async def test_explicit_null_round_trips_as_null_not_coerced(pool):
    await _run_migration(pool)
    name = await _insert_node(pool, None)
    async with pool.acquire() as conn:
        stored = await conn.fetchval(
            "SELECT gate_policy FROM catalog_nodes WHERE name = $1", name
        )
    assert stored is None


@pytest.mark.asyncio
async def test_rejects_a_value_outside_the_declared_set(pool):
    await _run_migration(pool)
    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        await _insert_node(pool, "sorta_fail_open")
