"""The registry's single write path.

POST is the seeder's door, not an editing surface. The test asserts the
upsert semantics the seeder relies on — re-running must update rather than
conflict, because a seeder that 409s on its second run is the tracker #117
defect wearing a different hat.

Runs against the real repository (same convention as
test_agent_definition_repository.py): the router does nothing but delegate,
so a mocked repo would only prove the mock was wired correctly. Rows are
`test-`-prefixed and cleaned up by prefix per conftest.py's convention.
"""
import os
from contextlib import asynccontextmanager

import asyncpg
import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.implementations.agent_definition_repository import PostgresAgentDefinitionRepository
from src.routers.agent_definitions import router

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
        # Postgres the running system uses. "coder" is a real pipeline role
        # Task 7's seeder writes here — deleting by that literal name would
        # erase live seeded data on every test run.
        await conn.execute("DELETE FROM agents WHERE name LIKE 'test-%'")


@pytest.fixture
def client():
    # The pool must be created inside the app's own lifespan, not in the
    # pytest-asyncio fixture loop: TestClient drives the app from its own
    # portal thread/loop, and an asyncpg pool built on a different loop than
    # the one issuing the query raises "attached to a different loop". This
    # mirrors how src/main.py wires the real app's pool.
    @asynccontextmanager
    async def _lifespan(app: FastAPI):
        pool = await asyncpg.create_pool(DB_URL)
        app.state.agent_definition_repo = PostgresAgentDefinitionRepository(pool)
        yield
        await pool.close()

    app = FastAPI(lifespan=_lifespan)
    app.include_router(router)
    with TestClient(app) as test_client:
        yield test_client


MODEL = {"model": "m", "provider_id": "p"}
PROMPT = {"system": "s", "task_template": "Complete task:\n{{ task }}"}


def test_post_creates_a_definition(client):
    body = {
        "namespace": "local",
        "name": "test-coder",
        "version": 1,
        "description": "Writes the implementation.",
        "prompt": {"system": "You are a coder.", "task_template": "Complete task:\n{{ task }}"},
        "model_binding": {"model": "m", "provider_id": "p"},
    }

    res = client.post("/agent-definitions", json=body)

    assert res.status_code == 200
    assert res.json()["name"] == "test-coder"
    assert res.json()["prompt"]["system"] == "You are a coder."


def test_post_same_name_with_new_content_and_no_version_makes_version_two(client):
    """C9: a published version is never rewritten; new content gets the next number."""
    body = {"name": "test-coder", "description": "first", "model_binding": MODEL, "prompt": PROMPT}
    first = client.post("/agent-definitions", json=body).json()
    second = client.post("/agent-definitions", json={**body, "description": "second"}).json()

    assert (first["version"], second["version"]) == (1, 2)
    v1 = client.get("/agent-definitions/test-coder", params={"version": 1}).json()
    assert v1["description"] == "first"


def test_post_identical_body_is_a_no_op(client):
    body = {"name": "test-coder", "description": "same", "model_binding": MODEL, "prompt": PROMPT}
    client.post("/agent-definitions", json=body)

    res = client.post("/agent-definitions", json=body)

    assert res.status_code == 200 and res.json()["version"] == 1
    listing = client.get("/agent-definitions").json()
    assert len([d for d in listing if d["name"] == "test-coder"]) == 1


def test_post_explicit_existing_version_with_different_content_is_409(client):
    body = {"name": "test-coder", "version": 1, "description": "first", "model_binding": MODEL, "prompt": PROMPT}
    client.post("/agent-definitions", json=body)

    res = client.post("/agent-definitions", json={**body, "description": "rewrite"})

    assert res.status_code == 409


def test_post_explicit_existing_version_with_identical_content_is_200(client):
    body = {"name": "test-coder", "version": 1, "description": "first", "model_binding": MODEL, "prompt": PROMPT}
    client.post("/agent-definitions", json=body)

    assert client.post("/agent-definitions", json=body).status_code == 200


def test_post_without_a_model_is_422_naming_the_model(client):
    """A pin cannot be cut for an agent with no model, so refuse it at the door."""
    res = client.post("/agent-definitions", json={"name": "test-no-model"})

    assert res.status_code == 422
    assert "model_binding.model" in res.text


def test_post_preserves_null_versus_empty_concepts(client):
    """None means 'no source declared this'; {} means 'declared, and empty'.
    The write path must not collapse them — the whole column design and the
    derivation that feeds it depend on telling those two apart."""
    body = {
        "namespace": "local",
        "name": "test-null-concepts",
        "version": 1,
        "skills": None,
        "output_contract": {},
        "model_binding": MODEL, "prompt": PROMPT,
    }

    client.post("/agent-definitions", json=body)

    stored = client.get("/agent-definitions/test-null-concepts").json()
    assert stored["skills"] is None
    assert stored["output_contract"] == {}


def test_post_rejects_the_retired_attachment_keys_naming_them(client):
    body = {"name": "test-bad-skills", "model_binding": MODEL, "prompt": PROMPT, "skills": {"attached_skills": ["a"]}}

    res = client.post("/agent-definitions", json=body)

    assert res.status_code == 422
    assert "attached_skills" in res.text


def test_post_rejects_a_boolean_readonly(client):
    body = {"name": "test-bad-readonly", "model_binding": MODEL, "prompt": PROMPT, "execution_environment": {"readonly": True}}

    res = client.post("/agent-definitions", json=body)

    assert res.status_code == 422
    assert "readonly" in res.text


def test_post_accepts_the_contract_shape(client):
    body = {
        "name": "test-good-wire",
        "model_binding": MODEL, "prompt": PROMPT,
        "skills": {"names": ["a"], "prompts": ["p"], "tools": ["read"], "pi_tools": ["read"]},
        "execution_environment": {"readonly": ["."], "sandbox_mode": "local"},
    }

    assert client.post("/agent-definitions", json=body).status_code == 200


@pytest.mark.parametrize("prompt", [None, {}, {"system": "s"}, {"system": "s", "task": "t"}, {"system": "s", "task_template": ""}])
def test_post_without_a_task_template_is_422_naming_it(client, prompt):
    """The runner renders prompt.task_template for every attempt; without it a run
    crashed mid-way with a template-library error instead of being refused here."""
    body = {"name": "test-no-template", "model_binding": MODEL}
    if prompt is not None:
        body["prompt"] = prompt
    res = client.post("/agent-definitions", json=body)

    assert res.status_code == 422
    assert "prompt.task_template" in res.text
