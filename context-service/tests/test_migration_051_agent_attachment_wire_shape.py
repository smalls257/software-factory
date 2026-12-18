"""Migration 051: agents saved in the retired attachment/readonly shape read back in the new one."""
import json
import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

SQL = (Path(__file__).parents[1] / "migrations" / "051_agent_attachment_wire_shape.sql").read_text()


@pytest_asyncio.fixture
async def conn():
    connection = await asyncpg.connect(os.environ["TEST_POSTGRES_URL"])
    transaction = connection.transaction()
    await transaction.start()
    yield connection
    await transaction.rollback()
    await connection.close()


async def _seed(conn, name, skills, env):
    await conn.execute(
        "INSERT INTO agents (namespace, name, version, skills, execution_environment) VALUES ('mig051', $1, 1, $2::jsonb, $3::jsonb)",
        name, None if skills is None else json.dumps(skills), json.dumps(env))


async def _read(conn, name):
    row = await conn.fetchrow("SELECT skills, execution_environment FROM agents WHERE namespace='mig051' AND name=$1", name)
    return json.loads(row["skills"]), json.loads(row["execution_environment"])


@pytest.mark.asyncio
async def test_old_keys_move_and_merge_without_duplicates(conn):
    await _seed(conn, "a", {"attached_skills": ["x", "y"], "names": ["y", "z"], "attached_prompts": ["p"]}, {"readonly": True})

    await conn.execute(SQL)

    skills, env = await _read(conn, "a")
    assert sorted(skills["names"]) == ["x", "y", "z"]
    assert skills["prompts"] == ["p"]
    assert "attached_skills" not in skills and "attached_prompts" not in skills
    assert env["readonly"] == ["."]


@pytest.mark.asyncio
async def test_false_becomes_empty_and_lists_and_null_rows_are_untouched(conn):
    await _seed(conn, "b", {"pi_extension": "x.ts"}, {"readonly": False})
    await _seed(conn, "c", None, {"readonly": ["tests/"]})

    await conn.execute(SQL)
    await conn.execute(SQL)

    assert await _read(conn, "b") == ({"pi_extension": "x.ts"}, {"readonly": []})
    row = await conn.fetchrow("SELECT skills, execution_environment FROM agents WHERE namespace='mig051' AND name='c'")
    assert row["skills"] is None and json.loads(row["execution_environment"]) == {"readonly": ["tests/"]}
