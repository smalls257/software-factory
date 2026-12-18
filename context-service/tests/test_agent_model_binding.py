"""Filling in the model of a published agent version that declared none.

A pin names an exact `agent:name@version`, so publishing a newer, bound version
cannot help a Loop that pins the unbound one. A version with no model can never
have been pinned, so supplying one changes no run's meaning; an existing model
is never rewritten. Runs against the real repository, like the sibling suites.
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
from src.starter_kit import KitSettings, sync_starter_kit
from src.implementations.prompt_repository import PromptRepository
from src.implementations.skill_repository import SkillRepository
from tests.starter_kit.kit_fixtures import FakeRegistry, write_kit

DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql://postgres:postgres@localhost:5432/factory_orchestrator")
PREFIX = "test-bind-"
NAME = f"{PREFIX}coder"
BINDING = {"model": "fake-model", "provider_id": "fake-provider"}


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DB_URL)
    await _clean(p)
    yield p
    await _clean(p)
    await p.close()


async def _clean(pool) -> None:
    async with pool.acquire() as conn:
        for table in ("agents", "skills", "prompts"):
            await conn.execute(f"DELETE FROM {table} WHERE name LIKE '{PREFIX}%'")


@pytest.fixture
def client():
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


def _bind(client, binding=BINDING, version=1, name=NAME):
    return client.put(f"/agent-definitions/{name}/versions/{version}/model-binding", json=binding)


async def _sync(pool, kit):
    return await sync_starter_kit(
        KitSettings("required", kit), skill_repo=SkillRepository(pool), prompt_repo=PromptRepository(pool),
        agent_def_repo=PostgresAgentDefinitionRepository(pool), loop_repo=FakeRegistry(), declared_actions={})


@pytest_asyncio.fixture
async def seeded(pool, tmp_path):
    kit = write_kit(tmp_path, prefix=PREFIX)
    await _sync(pool, kit)
    return kit


@pytest.mark.asyncio
async def test_binding_an_unbound_version_sets_it_in_place(seeded, client):
    res = _bind(client)

    assert res.status_code == 200
    stored = client.get(f"/agent-definitions/{NAME}", params={"version": 1}).json()
    assert stored["model_binding"] == BINDING and stored["version"] == 1


@pytest.mark.asyncio
async def test_binding_the_same_model_again_is_a_no_op(seeded, client):
    _bind(client)

    assert _bind(client).status_code == 200


@pytest.mark.asyncio
async def test_an_existing_model_is_never_replaced(seeded, client):
    _bind(client)

    res = _bind(client, {"model": "other-model", "provider_id": "fake-provider"})

    assert res.status_code == 409
    stored = client.get(f"/agent-definitions/{NAME}", params={"version": 1}).json()
    assert stored["model_binding"] == BINDING


@pytest.mark.asyncio
async def test_unknown_version_is_404(seeded, client):
    res = _bind(client, version=99)

    assert res.status_code == 404 and NAME in res.json()["detail"]


@pytest.mark.asyncio
async def test_blank_model_is_422(seeded, client):
    assert _bind(client, {"model": "  ", "provider_id": "p"}).status_code == 422


@pytest.mark.asyncio
async def test_boot_sync_keeps_a_binding_set_through_the_api(pool, seeded, client):
    _bind(client)

    report = await _sync(pool, seeded)

    stored = await PostgresAgentDefinitionRepository(pool).get_agent_definition(NAME, "local", 1)
    assert report.status == "ok" and stored["model_binding"] == BINDING
