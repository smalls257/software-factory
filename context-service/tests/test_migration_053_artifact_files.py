"""Migration 053: skills and plugins store their whole directory as `files`."""
import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from src.implementations.plugin_repository import PluginRepository
from src.implementations.skill_repository import SkillRepository
from src.models.artifact_models import Plugin, Skill

SQL = (Path(__file__).parents[1] / "migrations" / "053_artifact_files.sql").read_text()
FILES = [{"path": "SKILL.md", "content": "body"}, {"path": "scripts/run.sh", "content": "echo hi"}]


@pytest_asyncio.fixture
async def pool():
    pool = await asyncpg.create_pool(os.environ["TEST_POSTGRES_URL"], min_size=1, max_size=2)
    async with pool.acquire() as conn:
        await conn.execute(SQL)
    yield pool
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM skills WHERE namespace = 'test-m053'")
        await conn.execute("DELETE FROM plugins WHERE namespace = 'test-m053'")
    await pool.close()


@pytest.mark.asyncio
async def test_skill_files_roundtrip_and_default_to_empty(pool):
    repo = SkillRepository(pool)
    await repo.upsert_from_source(Skill(namespace="test-m053", name="with", files=FILES))
    await repo.create(Skill(namespace="test-m053", name="without"))

    assert (await repo.get_by_name("with", namespace="test-m053")).files == FILES
    assert (await repo.get_by_name("without", namespace="test-m053")).files == []


@pytest.mark.asyncio
async def test_resync_replaces_skill_files(pool):
    repo = SkillRepository(pool)
    await repo.upsert_from_source(Skill(namespace="test-m053", name="s", files=FILES))
    await repo.upsert_from_source(Skill(namespace="test-m053", name="s", files=FILES[:1]))

    assert (await repo.get_by_name("s", namespace="test-m053")).files == FILES[:1]


@pytest.mark.asyncio
async def test_plugin_files_roundtrip_and_resync_reenables(pool):
    repo = PluginRepository(pool)
    await repo.upsert_from_source(Plugin(namespace="test-m053", name="p", files=FILES))
    await repo.update("p", {"enabled": False}, namespace="test-m053")

    await repo.upsert_from_source(Plugin(namespace="test-m053", name="p", files=FILES[:1]))

    plugin = await repo.get_by_name("p", namespace="test-m053")
    assert plugin.files == FILES[:1] and plugin.enabled is True
