"""Migration 054: a script node's runtime survives create, update and the version snapshot."""
from __future__ import annotations

import os

import asyncpg
import pytest
import pytest_asyncio

from src.implementations.catalog_repository import CatalogNodeRepository
from src.models import CatalogNode, NodeType

DB_URL = os.environ["TEST_POSTGRES_URL"] if "TEST_POSTGRES_URL" in os.environ else None
pytestmark = pytest.mark.skipif(DB_URL is None, reason="needs TEST_POSTGRES_URL")


@pytest_asyncio.fixture
async def repo():
    pool = await asyncpg.create_pool(DB_URL)
    yield CatalogNodeRepository(pool)
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM catalog_nodes WHERE name LIKE 'test-script-%'")
    await pool.close()


@pytest.mark.asyncio
async def test_runtime_and_source_round_trip_and_are_in_the_pinned_snapshot(repo):
    node = CatalogNode(name="test-script-a", node_type=NodeType.ACTION, runtime="python", source_code="print('{}')")
    await repo.create(node)
    stored = await repo.get_by_name("test-script-a")
    assert (stored.runtime, stored.source_code) == ("python", "print('{}')")
    assert (await repo.list_versions("test-script-a"))[0].config_snapshot["runtime"] == "python"


@pytest.mark.asyncio
async def test_update_can_change_source_and_keeps_runtime(repo):
    await repo.create(CatalogNode(name="test-script-b", node_type=NodeType.ACTION, runtime="python", source_code="a"))
    updated = await repo.update("test-script-b", {"source_code": "b"})
    assert (updated.runtime, updated.source_code, updated.version) == ("python", "b", 2)
