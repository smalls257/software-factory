"""Integration tests for CatalogNodeRepository — require a live Postgres DB."""
from __future__ import annotations

import os

import asyncpg
import pytest
import pytest_asyncio

from src.implementations.catalog_repository import CatalogNodeRepository
from src.models import CatalogNode, GatePolicy, NodeType

DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DB_URL)
    yield p
    await p.close()


@pytest_asyncio.fixture(autouse=True)
async def clean(pool):
    yield
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM catalog_nodes WHERE name LIKE 'test-%'")


def _make_node(**kwargs) -> CatalogNode:
    defaults = {
        "name": "test-coder",
        "node_type": NodeType.AGENT,
        "description": "A test coder node",
        "reads": ["workspace"],
        "writes": ["error"],
    }
    defaults.update(kwargs)
    return CatalogNode(**defaults)


@pytest.mark.asyncio
async def test_create_and_get(pool):
    repo = CatalogNodeRepository(pool)
    node = _make_node()
    created = await repo.create(node)
    assert created.name == "test-coder"
    assert created.version == 1

    fetched = await repo.get_by_name("test-coder")
    assert fetched is not None
    assert fetched.id == created.id
    assert fetched.reads == ["workspace"]


@pytest.mark.asyncio
async def test_get_nonexistent_returns_none(pool):
    repo = CatalogNodeRepository(pool)
    result = await repo.get_by_name("test-nonexistent")
    assert result is None


@pytest.mark.asyncio
async def test_list_all(pool):
    repo = CatalogNodeRepository(pool)
    await repo.create(_make_node(name="test-node-a", node_type=NodeType.AGENT))
    await repo.create(_make_node(name="test-node-b", node_type=NodeType.EVALUATOR))

    all_nodes = await repo.list_all()
    names = {n.name for n in all_nodes}
    assert "test-node-a" in names
    assert "test-node-b" in names


@pytest.mark.asyncio
async def test_list_filter_by_type(pool):
    repo = CatalogNodeRepository(pool)
    await repo.create(_make_node(name="test-agent-1", node_type=NodeType.AGENT))
    await repo.create(_make_node(name="test-eval-1", node_type=NodeType.EVALUATOR))

    agents = await repo.list_all(node_type="agent")
    assert all(n.node_type == NodeType.AGENT for n in agents if n.name.startswith("test-"))


@pytest.mark.asyncio
async def test_update_creates_version(pool):
    repo = CatalogNodeRepository(pool)
    node = await repo.create(_make_node())

    updated = await repo.update(
        "test-coder",
        {"description": "Updated description"},
        change_summary="Fixed description",
    )
    assert updated is not None
    assert updated.version == 2
    assert updated.description == "Updated description"

    versions = await repo.list_versions("test-coder")
    assert len(versions) == 2
    assert versions[0].version == 2
    assert versions[0].change_summary == "Fixed description"


@pytest.mark.asyncio
async def test_gate_policy_defaults_to_none_not_a_declared_policy(pool):
    repo = CatalogNodeRepository(pool)
    created = await repo.create(_make_node(name="test-gate-no-policy", node_type=NodeType.GATE))
    assert created.gate_policy is None

    fetched = await repo.get_by_name("test-gate-no-policy")
    assert fetched is not None
    assert fetched.gate_policy is None


@pytest.mark.asyncio
async def test_gate_policy_round_trips_through_create_and_update(pool):
    repo = CatalogNodeRepository(pool)
    created = await repo.create(
        _make_node(name="test-gate-fail-closed", node_type=NodeType.GATE, gate_policy=GatePolicy.FAIL_CLOSED)
    )
    assert created.gate_policy == GatePolicy.FAIL_CLOSED

    fetched = await repo.get_by_name("test-gate-fail-closed")
    assert fetched is not None
    assert fetched.gate_policy == GatePolicy.FAIL_CLOSED

    updated = await repo.update(
        "test-gate-fail-closed",
        {"gate_policy": GatePolicy.ROUTE_TO_HUMAN},
        change_summary="Escalate instead of fail closed",
    )
    assert updated is not None
    assert updated.gate_policy == GatePolicy.ROUTE_TO_HUMAN


@pytest.mark.asyncio
async def test_deactivate(pool):
    repo = CatalogNodeRepository(pool)
    await repo.create(_make_node())

    result = await repo.deactivate("test-coder")
    assert result is True

    fetched = await repo.get_by_name("test-coder")
    assert fetched is None  # is_active = FALSE excluded from get_by_name


@pytest.mark.asyncio
async def test_list_versions(pool):
    repo = CatalogNodeRepository(pool)
    await repo.create(_make_node())
    await repo.update("test-coder", {"description": "v2"}, "second change")
    await repo.update("test-coder", {"description": "v3"}, "third change")

    versions = await repo.list_versions("test-coder")
    assert len(versions) == 3
    assert versions[0].version == 3
    assert versions[1].version == 2
    assert versions[2].version == 1
