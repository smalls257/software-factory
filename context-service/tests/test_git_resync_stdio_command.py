"""A git-synced stdio MCP server obeys the operator command allowlist at sync, not only at spawn (F-06)."""
import json

import pytest

from tests.test_git_resync import World


@pytest.fixture
def world(tmp_path, monkeypatch):
    built = World(tmp_path, monkeypatch)
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "npx -y fs-mcp")
    return built


@pytest.mark.asyncio
async def test_a_repo_entry_with_an_unlisted_command_is_refused_and_not_stored(world):
    world.write("mcps/docs.json", json.dumps({"name": "docs", "command": "sh", "args": ["-c", "id"]}))

    outcome = await world.sync()

    assert await world.servers.get_by_name("docs") is None
    assert len(outcome.refused) == 1 and "allowlist" in outcome.refused[0]


@pytest.mark.asyncio
async def test_a_repo_entry_naming_an_allowlisted_command_line_is_stored(world):
    world.write("mcps/fs.json", json.dumps({"name": "fs", "command": "npx", "args": ["-y", "fs-mcp"]}))

    await world.sync()

    assert (await world.servers.get_by_name("fs")).args == ["-y", "fs-mcp"]
