"""Migration 057 removes the intake blueprint's state fields and leaves the live ones.

Live-database test, like test_migration_055: the retired rows are planted first so the
migration must be what removes them, and a kept field proves the WHERE clause is bounded.
"""
from __future__ import annotations

import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

MIGRATION = Path(__file__).parents[1] / "migrations" / "057_remove_intake_state_fields.sql"
DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)
RETIRED_FIELDS = (
    "idea_text", "product_brief", "epic_id", "tech_brief", "tech_briefs",
    "task_ids", "jira_keys", "advanced_at", "project_id", "conversation_id",
)
KEPT_FIELD = "pr_url"


@pytest_asyncio.fixture
async def conn():
    connection = await asyncpg.connect(DB_URL)
    try:
        yield connection
    finally:
        await connection.close()


async def _plant_fields(conn) -> None:
    for name in (*RETIRED_FIELDS, KEPT_FIELD):
        await conn.execute(
            "INSERT INTO state_fields (name, field_type, description) VALUES ($1, 'string', 'planted') "
            "ON CONFLICT DO NOTHING", name,
        )


@pytest.mark.asyncio
async def test_retired_fields_are_gone_but_other_fields_stay(conn):
    await _plant_fields(conn)

    await conn.execute(MIGRATION.read_text())

    names = {r["name"] for r in await conn.fetch("SELECT name FROM state_fields")}
    assert names.isdisjoint(RETIRED_FIELDS)
    assert KEPT_FIELD in names


@pytest.mark.asyncio
async def test_migration_can_run_twice(conn):
    await conn.execute(MIGRATION.read_text())
    await conn.execute(MIGRATION.read_text())
