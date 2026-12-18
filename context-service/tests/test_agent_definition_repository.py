"""Round-trip for the agents registry.

The upsert path is what slice 2's derivation writes through, so a field that
silently fails to persist would make the derivation's parity test compare a
value against itself and pass while the registry stayed empty.

No shared DB-pool fixture exists in conftest.py — every repository test file
in this package opens its own `pool` fixture (see test_catalog_repository.py)
rather than sharing one across the event-loop-scoping pytest-asyncio uses
here. This file follows that convention.
"""
import os

import asyncpg
import pytest
import pytest_asyncio

from src.implementations.agent_definition_repository import PostgresAgentDefinitionRepository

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
        # Prefix-scoped, not exact-match: this suite runs against the same
        # Postgres the running system uses (see conftest.py's stated
        # convention). "coder" is a real pipeline role Task 7's seeder writes
        # into this table — deleting by that literal name would erase live
        # seeded data on every test run. Only the throwaway `test-`-prefixed
        # rows this file creates are fair game, across every namespace it uses.
        await conn.execute("DELETE FROM agents WHERE name LIKE 'test-%'")


@pytest.fixture
def repo(pool):
    return PostgresAgentDefinitionRepository(pool)


def _definition(**overrides):
    base = {
        "namespace": "local",
        "name": "test-coder",
        "version": 1,
        "description": "Writes the implementation.",
        "prompt": {"system": "You are a coder.", "task_template": "Implement {{ task }}."},
        "params": [{"key": "task", "input_type": "string", "requirement": "required"}],
        "model_binding": {"model": "qwen/qwen3.6-35b-a3b", "provider_id": "local-llama"},
        "skills": {"pi_tools": ["read", "write"], "pi_extension": "/opt/pi/coder.js"},
        "output_contract": {"submit_tool": "submit_coder_report", "output_file": "report.json"},
        "execution_environment": {"unix_user": "agent-factory", "readonly": [], "max_retries": 2},
        "derived_from": {"recipe": "factory/recipes/coder.yaml", "catalog_node": "coder"},
    }
    return {**base, **overrides}


@pytest.mark.asyncio
async def test_upsert_then_get_round_trips_every_concept(repo):
    await repo.upsert_agent_definition(_definition())

    row = await repo.get_agent_definition("test-coder")

    assert row["prompt"]["system"] == "You are a coder."
    assert row["model_binding"]["provider_id"] == "local-llama"
    assert row["execution_environment"]["unix_user"] == "agent-factory"
    assert row["output_contract"]["submit_tool"] == "submit_coder_report"
    assert row["params"][0]["key"] == "task"
    assert row["derived_from"]["recipe"] == "factory/recipes/coder.yaml"


@pytest.mark.asyncio
async def test_get_returns_none_for_an_unknown_name(repo):
    """None means 'no such agent'. The caller distinguishes that from a failed
    lookup by the fact that a failed lookup raises."""
    assert await repo.get_agent_definition("no-such-agent") is None


@pytest.mark.asyncio
async def test_same_name_in_two_namespaces_coexists(repo):
    """The whole point of carrying namespace from day 1 — if this raised on the
    unique constraint, the column would be decoration."""
    await repo.upsert_agent_definition(_definition())
    await repo.upsert_agent_definition(_definition(namespace="acme"))

    local = await repo.get_agent_definition("test-coder", namespace="local")
    acme = await repo.get_agent_definition("test-coder", namespace="acme")

    assert local["namespace"] == "local"
    assert acme["namespace"] == "acme"


@pytest.mark.asyncio
async def test_is_active_false_round_trips(repo):
    """The write path must store what the model accepts.

    POST {"is_active": false} returning is_active: true means the column
    exists (migration 042) but the write path silently discards the value —
    the same shape as the fossil weight-field contract this branch deleted.
    """
    await repo.upsert_agent_definition(_definition(is_active=False))

    row = await repo.get_agent_definition("test-coder")

    assert row["is_active"] is False


@pytest.mark.asyncio
async def test_get_without_version_returns_the_highest(repo):
    await repo.upsert_agent_definition(_definition(version=1))
    await repo.upsert_agent_definition(_definition(version=2, description="v2"))

    assert (await repo.get_agent_definition("test-coder"))["description"] == "v2"


# --- C9: publishing never rewrites a published version (Distributed Monolith) ---

def _publishable(**overrides):
    return {k: v for k, v in _definition(**overrides).items() if k != "version"}


@pytest.mark.asyncio
async def test_publish_without_version_assigns_one_then_latest_plus_one(repo):
    first = await repo.publish_agent_definition(_publishable())
    second = await repo.publish_agent_definition(_publishable(description="changed"))

    assert (first.value["version"], second.value["version"]) == (1, 2)
    assert (await repo.get_agent_definition("test-coder", version=1))["description"] == "Writes the implementation."


@pytest.mark.asyncio
async def test_publish_identical_body_returns_latest_and_writes_nothing(repo):
    await repo.publish_agent_definition(_publishable())
    again = await repo.publish_agent_definition(_publishable())

    assert again.value["version"] == 1
    assert [a["version"] for a in await repo.list_agent_definitions() if a["name"] == "test-coder"] == [1]


@pytest.mark.asyncio
async def test_publish_explicit_existing_version_with_different_content_is_an_error(repo):
    await repo.publish_agent_definition(_publishable())
    outcome = await repo.publish_agent_definition(_definition(description="rewrite"))

    assert outcome.error.startswith("conflict")
    assert (await repo.get_agent_definition("test-coder", version=1))["description"] == "Writes the implementation."


@pytest.mark.asyncio
async def test_publish_explicit_existing_version_with_identical_content_is_ok(repo):
    await repo.publish_agent_definition(_publishable())
    outcome = await repo.publish_agent_definition(_definition())

    assert outcome.value["version"] == 1


@pytest.mark.asyncio
async def test_reseed_kit_agent_still_overwrites_in_place(repo):
    await repo.reseed_kit_agent(_definition())
    await repo.reseed_kit_agent(_definition(description="reseeded"))

    assert (await repo.get_agent_definition("test-coder"))["description"] == "reseeded"
