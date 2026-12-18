"""An agent whose tool servers cannot start must not start either."""

import json
import re
import sys
from pathlib import Path

import pytest

from factory.docker import warm_mcp_cache

FACTORY = Path(__file__).resolve().parents[1]
BOUND = ">=1.30.0,<2"


def test_every_image_installs_the_mcp_version_the_code_is_written_for():
    declared = re.search(r'"mcp\[cli\]([^"]*)"', (FACTORY / "pyproject.toml").read_text())
    # Images install the pinned requirements file, not an inline range (F-19); the pin must sit inside BOUND.
    pinned = re.search(r"^mcp==(\S+)$", (FACTORY / "docker/mcp-runtime-requirements.txt").read_text(), re.M)
    installers = [p.name for p in (FACTORY / "docker").glob("Dockerfile*")
                  if "mcp-runtime-requirements.txt" in p.read_text()]

    assert declared.group(1) == BOUND
    assert pinned and pinned.group(1).startswith("1.") and tuple(map(int, pinned.group(1).split("."))) >= (1, 30, 0)
    assert len(installers) == 4


@pytest.fixture
def warm(tmp_path, monkeypatch):
    monkeypatch.setattr(warm_mcp_cache, "MCP_JSON_PATH", tmp_path / "mcp.json")
    monkeypatch.setattr(warm_mcp_cache, "CACHE_PATH", tmp_path / "agent" / "mcp-cache.json")

    def run(**servers):
        (tmp_path / "mcp.json").write_text(json.dumps({"mcpServers": servers}))
        warm_mcp_cache.main()
        return json.loads((tmp_path / "agent" / "mcp-cache.json").read_text())["servers"]
    return run


def stdio_server(body):
    return {"command": sys.executable, "args": ["-c", body]}


ANSWERS = (
    "import json,sys\n"
    "for line in sys.stdin:\n"
    "    if json.loads(line)['id'] == 2:\n"
    "        print(json.dumps({'id': 2, 'result': {'tools': [{'name': 'log_response'}]}}), flush=True)\n"
)


def test_a_working_server_is_cached(warm):
    assert [t["name"] for t in warm(good=stdio_server(ANSWERS))["good"]["tools"]] == ["log_response"]


def test_a_server_that_crashes_stops_the_agent_and_is_named(warm):
    with pytest.raises(SystemExit, match="offered no tools: bad"):
        warm(good=stdio_server(ANSWERS), bad=stdio_server("raise ImportError('mcp 2.x')"))


def test_a_remote_server_may_declare_its_tools_later(warm):
    assert warm(remote={"transport": "http", "url": "http://x"})["remote"]["tools"] == []
