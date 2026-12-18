"""A git-synced MCP server that carries a literal secret is refused, and the refusal never echoes it.

Split from test_git_resync.py, which was over the module-size cap.
"""
import json

import pytest

from tests.test_git_resync import World


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["headers", "env_vars"])
async def test_git_mcp_server_carrying_a_literal_secret_is_refused_without_echoing_it(world, field):
    literal = "Bearer " + "x9" * 20
    key = "Authorization" if field == "headers" else "SERVICE_API_KEY"
    body = {"name": "docs", "transport": "http", "url": "https://d.example/mcp", field: {key: literal}}
    world.write("mcps/docs.json", json.dumps(body))

    outcome = await world.sync()

    assert await world.servers.get_by_name("docs") is None
    assert len(outcome.refused) == 1 and key in outcome.refused[0] and literal not in outcome.refused[0]
    assert outcome.mcp_servers_synced == 0


@pytest.mark.asyncio
async def test_git_mcp_server_update_to_a_literal_secret_keeps_the_stored_row(world):
    world.write("mcps/docs.json", json.dumps({"name": "docs", "command": "npx"}))
    await world.sync()
    world.write("mcps/docs.json", json.dumps({"name": "docs", "command": "npx", "env_vars": {"X_TOKEN": "hunter2-value"}}))

    outcome = await world.sync()

    assert (await world.servers.get_by_name("docs")).env_vars == {}
    assert outcome.refused and "hunter2-value" not in outcome.refused[0]
