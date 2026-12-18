"""publish_declared_action honors the declared version or refuses loudly."""
import json
import logging
import os
import uuid

import asyncpg
import pytest
import pytest_asyncio

from src.implementations.declared_action_store import publish_declared_action

DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql://postgres:postgres@localhost:5432/factory_orchestrator")
SECRETS = [
    {"name": "REGISTRY_USER", "scope_kind": "env", "required": False},
    {"name": "REGISTRY_PASSWORD", "scope_kind": "env", "required": True},
]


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
            "DELETE FROM catalog_node_versions WHERE catalog_node_id IN "
            "(SELECT id FROM catalog_nodes WHERE name LIKE 'test-%')"
        )
        await conn.execute("DELETE FROM catalog_nodes WHERE name LIKE 'test-%'")


@pytest.fixture
def name():
    return f"test-{uuid.uuid4().hex[:8]}"


def _manifest(name: str, version: int, **overrides) -> dict:
    base = {
        "name": name, "version": version, "title": "Test action",
        "description": "Does a thing. Use when testing.", "node_type": "action",
        "function_ref": "factory.catalog_nodes.example.NODE_IMPL.run",
        "reads": ["workspace"], "writes": ["artifact_ref"], "tags": ["deploy"],
        "gate_policy": None, "required_secrets": SECRETS, "operation_summary": "",
    }
    return {**base, **overrides}


async def _row(pool, name: str):
    async with pool.acquire() as conn:
        return await conn.fetchrow("SELECT * FROM catalog_nodes WHERE name = $1", name)


async def _snapshot_versions(pool, name: str) -> list[int]:
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT v.version FROM catalog_node_versions v JOIN catalog_nodes n "
            "ON n.id = v.catalog_node_id WHERE n.name = $1 ORDER BY v.version", name,
        )
    return [r["version"] for r in rows]


async def test_no_row_is_created_at_the_declared_version(pool, name):
    outcome = await publish_declared_action(pool, _manifest(name, 4))

    assert outcome == "created"
    assert (await _row(pool, name))["version"] == 4
    assert await _snapshot_versions(pool, name) == [4]


async def test_required_secrets_reach_the_stored_row_unchanged(pool, name):
    await publish_declared_action(pool, _manifest(name, 4))

    stored = json.loads((await _row(pool, name))["required_secrets"])
    assert stored == SECRETS


async def test_required_secrets_survive_an_update_unchanged(pool, name):
    await publish_declared_action(pool, _manifest(name, 2, required_secrets=[]))
    await publish_declared_action(pool, _manifest(name, 5))

    assert json.loads((await _row(pool, name))["required_secrets"]) == SECRETS


async def test_lower_row_version_is_updated_with_both_snapshots(pool, name):
    await publish_declared_action(pool, _manifest(name, 2))

    outcome = await publish_declared_action(pool, _manifest(name, 5, description="Newer."))

    row = await _row(pool, name)
    assert (outcome, row["version"], row["description"]) == ("updated", 5, "Newer.")
    assert await _snapshot_versions(pool, name) == [2, 5]


async def test_same_version_and_content_is_unchanged_without_new_snapshot(pool, name):
    await publish_declared_action(pool, _manifest(name, 3))

    outcome = await publish_declared_action(pool, _manifest(name, 3))

    assert outcome == "unchanged"
    assert await _snapshot_versions(pool, name) == [3]


async def test_same_version_different_content_conflicts_and_logs_error(pool, name, caplog):
    await publish_declared_action(pool, _manifest(name, 3))

    with caplog.at_level(logging.ERROR):
        outcome = await publish_declared_action(pool, _manifest(name, 3, description="Edited."))

    assert outcome == "conflict"
    assert (await _row(pool, name))["description"] == "Does a thing. Use when testing."
    assert any(r.levelno == logging.ERROR and name in r.getMessage() for r in caplog.records)


async def test_row_above_declared_version_is_left_alone(pool, name, caplog):
    await publish_declared_action(pool, _manifest(name, 9))

    with caplog.at_level(logging.WARNING):
        outcome = await publish_declared_action(pool, _manifest(name, 5, description="Older."))

    assert outcome == "ahead"
    row = await _row(pool, name)
    assert (row["version"], row["description"]) == (9, "Does a thing. Use when testing.")
    assert any(r.levelno == logging.WARNING and name in r.getMessage() for r in caplog.records)


async def test_update_keeps_an_action_the_operator_turned_off(pool, name):
    await publish_declared_action(pool, _manifest(name, 2))
    async with pool.acquire() as conn:
        await conn.execute("UPDATE catalog_nodes SET is_active = FALSE WHERE name = $1", name)

    await publish_declared_action(pool, _manifest(name, 5))

    row = await _row(pool, name)
    assert (row["version"], row["is_active"]) == (5, False)


async def test_update_clears_inline_source_the_manifest_does_not_declare(pool, name):
    await publish_declared_action(pool, _manifest(name, 2))
    async with pool.acquire() as conn:
        await conn.execute("UPDATE catalog_nodes SET source_code = 'old' WHERE name = $1", name)

    await publish_declared_action(pool, _manifest(name, 5))

    assert (await _row(pool, name))["source_code"] is None
