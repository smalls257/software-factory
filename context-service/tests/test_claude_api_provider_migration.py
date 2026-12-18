"""Migration 063 seeds the hosted-key provider the guide names, without breaking installs that never set a key."""
from __future__ import annotations

import json

import pytest
import pytest_asyncio

from src.core.env_allowlist import unlisted_literal_problem
from src.core.secret_refs import secret_literal_problem, secret_names_in
from tests.export_support import rolled_back_conn
from tests.test_secret_migrations import MIGRATIONS


@pytest_asyncio.fixture
async def conn():
    async with rolled_back_conn() as connection:
        await connection.execute("DELETE FROM providers WHERE id = 'claude-api'")
        yield connection


async def _seed(conn):
    await conn.execute(next(MIGRATIONS.glob("063_*.sql")).read_text())
    return await conn.fetchrow("SELECT * FROM providers WHERE id = 'claude-api'")


@pytest.mark.asyncio
async def test_the_seeded_provider_is_the_documented_one_and_is_not_the_default(conn):
    row = await _seed(conn)
    assert row["display_name"] == "Claude API (hosted key)" and row["agent_provider"] == "claude_code"
    assert row["base_url"] == "https://api.anthropic.com" and row["is_default"] is False
    assert [m["id"] for m in json.loads(row["available_models"])] == ["claude-sonnet-5-5", "claude-haiku-5-5"]
    assert json.loads(row["engines"]) == {"cli": {"bin": "claude", "env_vars": {}}}


@pytest.mark.asyncio
async def test_the_seeded_env_passes_the_write_time_secret_rules_and_names_one_secret(conn):
    env = json.loads((await _seed(conn))["env_vars"])
    problems = [secret_literal_problem(k, v) or unlisted_literal_problem(k, v) for k, v in env.items()]
    assert problems == [None, None, None]
    assert secret_names_in(env) == {"model_api_key"}


@pytest.mark.asyncio
async def test_it_is_inactive_so_no_worker_secret_is_required_until_the_operator_opts_in(conn):
    assert (await _seed(conn))["is_active"] is False


@pytest.mark.asyncio
async def test_an_existing_row_is_kept(conn):
    await conn.execute("INSERT INTO providers (id, display_name, agent_provider) VALUES ('claude-api', 'mine', 'x')")
    assert (await _seed(conn))["display_name"] == "mine"
