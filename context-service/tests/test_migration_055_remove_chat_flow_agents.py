"""Migration 055 removes the chat-flow agents' role config, their tool server, and intake_tasks.

Live-database test, like test_migration_043: a `substring in sql` check cannot tell a
DELETE that matched rows from one whose WHERE clause matched nothing, so the rows are
planted first and the migration must be the thing that removes them.
"""
from __future__ import annotations

import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

MIGRATION = Path(__file__).parents[1] / "migrations" / "055_remove_chat_flow_agents.sql"
DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)
RETIRED_ROLES = ("project_lead", "intake", "architect")
KEPT_ROLE = "coder"


@pytest_asyncio.fixture
async def conn():
    connection = await asyncpg.connect(DB_URL)
    try:
        yield connection
    finally:
        await connection.close()


async def _plant_retired_rows(conn) -> None:
    for role in (*RETIRED_ROLES, KEPT_ROLE):
        await conn.execute(
            "INSERT INTO agent_scoring_profiles (role, display_name) VALUES ($1, $1) "
            "ON CONFLICT DO NOTHING", role,
        )
    await conn.execute(
        "INSERT INTO mcp_servers (name) VALUES ('intake_tools') ON CONFLICT DO NOTHING"
    )
    await conn.execute(
        "CREATE TABLE IF NOT EXISTS intake_tasks (id UUID PRIMARY KEY DEFAULT gen_random_uuid())"
    )


@pytest.mark.asyncio
async def test_retired_roles_server_and_table_are_gone_but_other_roles_stay(conn):
    await _plant_retired_rows(conn)

    await conn.execute(MIGRATION.read_text())

    roles = {r["role"] for r in await conn.fetch("SELECT role FROM agent_scoring_profiles")}
    assert roles.isdisjoint(RETIRED_ROLES)
    assert KEPT_ROLE in roles
    assert await conn.fetchval("SELECT count(*) FROM mcp_servers WHERE name = 'intake_tools'") == 0
    assert await conn.fetchval("SELECT to_regclass('intake_tasks')") is None


@pytest.mark.asyncio
async def test_migration_can_run_twice(conn):
    await conn.execute(MIGRATION.read_text())
    await conn.execute(MIGRATION.read_text())
