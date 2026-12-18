"""The publish rules against the real Postgres repositories (the sl_w0_06 test database)."""

import os

import asyncpg
import pytest
import pytest_asyncio

from src.implementations.agent_definition_repository import PostgresAgentDefinitionRepository
from src.implementations.prompt_repository import PromptRepository
from src.implementations.skill_repository import SkillRepository
from src.starter_kit import KitSettings, sync_starter_kit

from .kit_fixtures import FakeRegistry, write_agent, write_kit, write_skill

DB_URL = os.getenv("TEST_POSTGRES_URL", "postgresql://postgres:postgres@localhost:5432/factory_orchestrator")
PREFIX = "test-kit-"


@pytest_asyncio.fixture
async def pool():
    pool = await asyncpg.create_pool(DB_URL)
    await _clean(pool)
    yield pool
    await _clean(pool)
    await pool.close()


async def _clean(pool) -> None:
    async with pool.acquire() as conn:
        for table in ("agents", "skills", "prompts"):
            await conn.execute(f"DELETE FROM {table} WHERE name LIKE '{PREFIX}%'")


async def _sync(pool, kit):
    return await sync_starter_kit(
        KitSettings("required", kit), skill_repo=SkillRepository(pool), prompt_repo=PromptRepository(pool),
        agent_def_repo=PostgresAgentDefinitionRepository(pool), loop_repo=FakeRegistry(), declared_actions={})


async def test_operator_model_binding_survives_a_second_sync(pool, tmp_path):
    kit = write_kit(tmp_path, prefix=PREFIX)
    first = await _sync(pool, kit)
    binding = {"model": "qwen", "provider_id": "local-llama"}
    async with pool.acquire() as conn:
        await conn.execute("UPDATE agents SET model_binding = $1::jsonb WHERE name = $2", '{"model": "qwen", "provider_id": "local-llama"}', f"{PREFIX}coder")
    second = await _sync(pool, kit)
    stored = await PostgresAgentDefinitionRepository(pool).get_agent_definition(f"{PREFIX}coder")
    assert (first.status, second.status) == ("ok", "ok") and stored["model_binding"] == binding


async def test_operator_skill_edit_and_switch_off_survive_a_second_sync(pool, tmp_path):
    kit = write_kit(tmp_path, prefix=PREFIX)
    await _sync(pool, kit)
    async with pool.acquire() as conn:
        await conn.execute("UPDATE skills SET instructions = 'operator edit', is_active = FALSE WHERE name = $1", f"{PREFIX}review")
    await _sync(pool, kit)
    stored = await SkillRepository(pool).get_by_name(f"{PREFIX}review")
    assert stored.instructions == "operator edit" and stored.is_active is False


async def test_higher_kit_version_moves_an_active_skill_forward(pool, tmp_path):
    kit = write_kit(tmp_path, prefix=PREFIX)
    await _sync(pool, kit)
    write_skill(kit, f"{PREFIX}review", version=2, body="new text")
    await _sync(pool, kit)
    stored = await SkillRepository(pool).get_by_name(f"{PREFIX}review")
    assert stored.version == 2 and "new text" in stored.instructions


async def test_upgrade_keeps_the_operators_model_and_off_switch(pool, tmp_path):
    kit = write_kit(tmp_path, prefix=PREFIX)
    await _sync(pool, kit)
    async with pool.acquire() as conn:
        await conn.execute("UPDATE agents SET model_binding = '{\"model\": \"m\"}', is_active = FALSE WHERE name = $1", f"{PREFIX}coder")
    write_agent(kit, f"{PREFIX}coder", version=2)
    await _sync(pool, kit)
    stored = await PostgresAgentDefinitionRepository(pool).get_agent_definition(f"{PREFIX}coder")
    assert (stored["version"], stored["model_binding"], stored["is_active"]) == (2, {"model": "m"}, False)
