"""Manifest loading and the seed loop."""
import json
import os
import uuid

import asyncpg
import pytest
import pytest_asyncio

from src.seed_actions import (
    ACTION_MANIFEST_DIR, declared_versions, load_action_manifests, seed_declared_actions,
)
from src.seed_actions import _recompute_hash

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
            "DELETE FROM catalog_node_versions WHERE catalog_node_id IN "
            "(SELECT id FROM catalog_nodes WHERE name LIKE 'test-%')"
        )
        await conn.execute("DELETE FROM catalog_nodes WHERE name LIKE 'test-%'")


def _signed_manifest(name: str, version: int) -> dict:
    manifest = {
        "name": name, "version": version, "title": "T", "description": "d", "node_type": "action",
        "function_ref": "factory.x.run", "reads": [], "writes": [], "tags": [], "gate_policy": None,
        "required_secrets": [], "operation_summary": "", "history": {},
    }
    return {**manifest, "content_hash": _recompute_hash(manifest)}


def _write(directory, manifest: dict) -> None:
    (directory / f"{manifest['name']}.json").write_text(json.dumps(manifest))


def test_empty_directory_raises(tmp_path):
    with pytest.raises(ValueError, match="no action manifests"):
        load_action_manifests(tmp_path)


def test_missing_directory_raises(tmp_path):
    with pytest.raises(ValueError, match="no action manifests"):
        load_action_manifests(tmp_path / "absent")


def test_tampered_description_fails_the_hash_check(tmp_path):
    manifest = _signed_manifest("test-a", 1)
    _write(tmp_path, {**manifest, "description": "tampered"})

    with pytest.raises(ValueError, match="content_hash"):
        load_action_manifests(tmp_path)


def test_manifests_load_sorted_by_name(tmp_path):
    for name in ("test-b", "test-a"):
        _write(tmp_path, _signed_manifest(name, 2))

    manifests = load_action_manifests(tmp_path)

    assert [m["name"] for m in manifests] == ["test-a", "test-b"]
    assert declared_versions(manifests) == {"test-a": 2, "test-b": 2}


def test_real_manifest_directory_loads():
    manifests = load_action_manifests(ACTION_MANIFEST_DIR)

    assert "build_docker_image" in declared_versions(manifests)


async def test_seed_returns_an_outcome_per_action(pool):
    names = [f"test-{uuid.uuid4().hex[:8]}" for _ in range(2)]
    manifests = [_signed_manifest(n, 4) for n in names]

    first = await seed_declared_actions(pool, manifests)
    second = await seed_declared_actions(pool, manifests)

    assert first == {n: "created" for n in names}
    assert second == {n: "unchanged" for n in names}
