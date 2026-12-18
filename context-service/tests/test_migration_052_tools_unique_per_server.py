"""Migration 052: a tool is identified by (server_id, name), so two servers may each expose `search`.

Forensic Coding guard: the schema, not a convention, says what identifies a tool.
"""
import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from src.implementations.tool_repository import ToolRepository
from src.models import ToolDef

SQL = (Path(__file__).parents[1] / "migrations" / "052_tools_unique_per_server.sql").read_text()


@pytest_asyncio.fixture
async def pool():
    pool = await asyncpg.create_pool(os.environ["TEST_POSTGRES_URL"], min_size=1, max_size=2)
    await _apply(pool)
    yield pool
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM mcp_servers WHERE name LIKE 'test-m052-%'")
        await conn.execute("DELETE FROM tools WHERE name LIKE 'test-m052-%'")
    await pool.close()


async def _apply(pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(SQL)


async def _server(pool, name: str) -> str:
    async with pool.acquire() as conn:
        return str(await conn.fetchval(
            "INSERT INTO mcp_servers (name, transport) VALUES ($1, 'stdio') RETURNING id", name))


@pytest.mark.asyncio
async def test_two_servers_can_each_expose_a_tool_with_the_same_name(pool):
    repo = ToolRepository(pool)
    first, second = await _server(pool, "test-m052-a"), await _server(pool, "test-m052-b")

    await repo.create(ToolDef(name="test-m052-search", server_id=first))
    await repo.create(ToolDef(name="test-m052-search", server_id=second))

    assert len(await repo.list_all(server_id=first)) == 1
    assert len(await repo.list_all(server_id=second)) == 1


@pytest.mark.asyncio
async def test_the_same_server_cannot_expose_a_name_twice(pool):
    repo = ToolRepository(pool)
    server = await _server(pool, "test-m052-a")
    await repo.create(ToolDef(name="test-m052-search", server_id=server))

    with pytest.raises(asyncpg.UniqueViolationError):
        await repo.create(ToolDef(name="test-m052-search", server_id=server))


@pytest.mark.asyncio
async def test_serverless_tools_stay_unique_by_name(pool):
    repo = ToolRepository(pool)
    await repo.create(ToolDef(name="test-m052-loose"))

    with pytest.raises(asyncpg.UniqueViolationError):
        await repo.create(ToolDef(name="test-m052-loose"))


@pytest.mark.asyncio
async def test_migration_is_rerunnable(pool):
    await _apply(pool)


@pytest.mark.asyncio
async def test_update_and_deactivate_address_one_tool_by_id(pool):
    repo = ToolRepository(pool)
    first, second = await _server(pool, "test-m052-a"), await _server(pool, "test-m052-b")
    kept = await repo.create(ToolDef(name="test-m052-search", server_id=first))
    other = await repo.create(ToolDef(name="test-m052-search", server_id=second))

    assert await repo.deactivate(other.id) is True
    reactivated = await repo.update(other.id, {"is_active": True, "description": "again"})

    assert reactivated is not None and reactivated.is_active and reactivated.description == "again"
    assert (await repo.get_by_id(kept.id)).is_active is True
