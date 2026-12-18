"""A Studio-authored loop survives publish, pin cut and the worker's graph build.

Violation prevented: Paper Tiger. The Studio serializer and the registry each
passed their own tests while no test proved a canvas-drawn loop could run.
The closure fixture is shared with factory/tests/test_studio_loop_graph_build.py,
which builds the worker graph from it; this test proves the registry still cuts
exactly that closure shape from the Studio-shaped definition.
"""
import json
import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from src.implementations.loop_repository import PostgresLoopRepository
from src.implementations.pin_repository import PostgresPinRepository

DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql://postgres:postgres@localhost:5432/factory_orchestrator")
REPO_ROOT = Path(__file__).resolve().parents[2]
CLOSURE_FIXTURE = REPO_ROOT / "factory" / "tests" / "fixtures" / "studio_loop_closure.json"
GOLDEN_DEFINITION = REPO_ROOT / "scripts" / "gates" / "wire" / "studio_loop_definition.golden.json"

CODER, REVIEWER = "agent:test-wp3b-coder@1", "agent:test-wp3b-reviewer@1"
OK = {"field": "error", "op": "is_null"}
FAIL = {"field": "error", "op": "is_not_null"}


def studio_shaped_definition() -> dict:
    return {
        "namespace": "local",
        "name": "test-wp3b-studio",
        "graph": {
            "entry_node": CODER,
            "nodes": [{"ref": CODER, "params": {"stack": "go"}}, REVIEWER],
            "edges": [
                {"source": CODER, "target": REVIEWER, "condition": OK},
                {"source": CODER, "target": "END", "condition": FAIL},
                {"source": REVIEWER, "target": "END", "condition": {"always": True}},
            ],
        },
    }


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DB_URL)
    async with p.acquire() as conn:
        for name in ("test-wp3b-coder", "test-wp3b-reviewer"):
            await conn.execute(
                "INSERT INTO agents (name, version, model_binding) VALUES ($1, 1, '{\"model\": \"m\"}')", name
            )
    yield p
    async with p.acquire() as conn:
        await conn.execute("DELETE FROM pins WHERE loop_version_id IN (SELECT lv.id FROM loop_versions lv "
                           "JOIN loops l ON l.id = lv.loop_id WHERE l.name LIKE 'test-wp3b-%')")
        await conn.execute("DELETE FROM loop_versions WHERE loop_id IN (SELECT id FROM loops WHERE name LIKE 'test-wp3b-%')")
        await conn.execute("DELETE FROM loops WHERE name LIKE 'test-wp3b-%'")
        await conn.execute("DELETE FROM agents WHERE name LIKE 'test-wp3b-%'")
    await p.close()


async def _cut(pool, definition: dict) -> dict:
    published = await PostgresLoopRepository(pool).publish_loop_version(definition)
    pin = await PostgresPinRepository(pool).cut_pin(published, definition["namespace"], {})
    return pin["closure"]


def _worker_view(closure: dict) -> dict:
    nodes = [{"id": n["id"], "kind": n["kind"]} for n in closure["nodes"]]
    return {"entry_node": closure["entry_node"], "nodes": nodes, "edges": closure["edges"]}


@pytest.mark.asyncio
async def test_studio_shaped_loop_cuts_the_closure_the_worker_graph_test_builds(pool):
    closure = await _cut(pool, studio_shaped_definition())

    expected = json.loads(CLOSURE_FIXTURE.read_text())
    assert _worker_view(closure) == _worker_view(expected)


@pytest.mark.asyncio
async def test_node_params_authored_in_the_studio_reach_the_cut_closure(pool):
    closure = await _cut(pool, studio_shaped_definition())

    coder = next(n for n in closure["nodes"] if n["name"] == "test-wp3b-coder")
    assert coder["config"]["params"] == {"stack": "go"}


@pytest.mark.asyncio
@pytest.mark.skipif(not GOLDEN_DEFINITION.exists(), reason="golden written by WP3-A; present after merge")
async def test_the_studio_serializers_golden_definition_passes_the_publish_gates(pool):
    definition = json.loads(GOLDEN_DEFINITION.read_text())
    published = await PostgresLoopRepository(pool).check_definition(definition)
    assert published is None
