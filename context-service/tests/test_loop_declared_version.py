"""A source-declared loop version is honored, or refused loudly."""
import os
import uuid

import asyncpg
import pytest
import pytest_asyncio

from src.implementations.loop_repository import LoopVersionConflict, PostgresLoopRepository

DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql://postgres:postgres@localhost:5432/factory_orchestrator")


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DB_URL)
    yield p
    await p.close()


@pytest_asyncio.fixture(autouse=True)
async def clean(pool):
    yield
    async with pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM loop_versions WHERE loop_id IN (SELECT id FROM loops WHERE name LIKE 'test-%')"
        )
        await conn.execute("DELETE FROM loops WHERE name LIKE 'test-%'")


@pytest.fixture
def repo(pool):
    return PostgresLoopRepository(pool)


def _chain(nodes) -> list:
    ends = [*nodes[1:], "END"]
    return [[source, target] for source, target in zip(nodes, ends)]


def _definition(name: str, nodes=("coder",), **overrides):
    base = {"namespace": "local", "name": name, "graph": {"nodes": list(nodes), "edges": _chain(nodes)}}
    return {**base, **overrides}


@pytest.fixture
def name():
    return f"test-{uuid.uuid4().hex[:8]}"


@pytest.mark.asyncio
async def test_declared_version_is_stored_as_declared(repo, name):
    row = await repo.publish_loop_version(_definition(name, version=3))

    assert row["version"] == 3


@pytest.mark.asyncio
async def test_same_content_at_same_declared_version_returns_the_same_row(repo, name):
    first = await repo.publish_loop_version(_definition(name, version=3))
    second = await repo.publish_loop_version(_definition(name, version=3))

    assert second["id"] == first["id"]


@pytest.mark.asyncio
async def test_different_content_at_a_taken_version_conflicts(repo, name):
    await repo.publish_loop_version(_definition(name, version=3))

    with pytest.raises(LoopVersionConflict, match="3"):
        await repo.publish_loop_version(_definition(name, nodes=("coder", "reviewer"), version=3))


@pytest.mark.asyncio
async def test_same_content_at_another_version_conflicts_naming_the_existing_one(repo, name):
    await repo.publish_loop_version(_definition(name, version=3))

    with pytest.raises(LoopVersionConflict, match="version 3"):
        await repo.publish_loop_version(_definition(name, version=4))


@pytest.mark.asyncio
async def test_undeclared_version_still_takes_max_plus_one(repo, name):
    await repo.publish_loop_version(_definition(name, version=3))

    row = await repo.publish_loop_version(_definition(name, nodes=("coder", "gate")))

    assert row["version"] == 4
