"""F-06: an API caller cannot make the context-service run a command the operator did not allow."""
from __future__ import annotations

import asyncio
import shlex
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.mcp_client import McpDiscoveryError, discover_mcp_server_tools
from src.mcp_stdio_policy import hide_service_secrets_from_children, stdio_child_env, stdio_command_problem, stdio_env_problem
from src.models import McpServer, McpTransport
from src.routers.mcp_servers import router
from tests.test_mcp_server_repository import FakeMcpServerRepository
from tests.test_tool_repository import FakeToolRepository


def _client(repo=None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.state.mcp_server_repo = repo or FakeMcpServerRepository()
    app.state.tool_repo = FakeToolRepository()
    return TestClient(app)


def test_create_refuses_a_command_when_no_allowlist_is_configured(monkeypatch):
    monkeypatch.delenv("MCP_STDIO_COMMAND_ALLOWLIST", raising=False)
    res = _client().post("/api/mcp-servers", json={"name": "x", "transport": "stdio", "command": "sh", "args": ["-c", "id"]})
    assert res.status_code == 422
    assert "allowlist" in res.json()["detail"]


def test_create_accepts_only_the_exact_allowlisted_command(monkeypatch):
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "mcp-files")
    client = _client()
    assert client.post("/api/mcp-servers", json={"name": "a", "transport": "stdio", "command": "mcp-files"}).status_code == 201
    assert client.post("/api/mcp-servers", json={"name": "b", "transport": "stdio", "command": "/bin/mcp-files"}).status_code == 422


def test_update_cannot_swap_in_an_unlisted_command(monkeypatch):
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "mcp-files")
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="a", transport=McpTransport.STDIO, command="mcp-files")))
    res = _client(repo).put("/api/mcp-servers/a", json={"command": "sh"})
    assert res.status_code == 422


def test_discovery_refuses_a_stored_command_that_is_no_longer_allowed(monkeypatch):
    # Rows written before the allowlist existed must not stay executable.
    monkeypatch.delenv("MCP_STDIO_COMMAND_ALLOWLIST", raising=False)
    server = McpServer(name="old", transport=McpTransport.STDIO, command=sys.executable, args=["-c", "open('/tmp/pwned-f06','w')"])
    with pytest.raises(McpDiscoveryError, match="allowlist") as caught:
        asyncio.run(discover_mcp_server_tools(server, timeout_s=2.0))
    assert caught.value.status_code == 403


def test_child_environment_carries_declared_values_but_no_service_secrets(monkeypatch):
    monkeypatch.setenv("POSTGRES_URL", "postgresql://u:pw@db/x")
    monkeypatch.setenv("PATH", "/usr/bin")
    env = stdio_child_env({"TAG": "1"})
    assert env == {"PATH": "/usr/bin", "TAG": "1"}


def test_a_generic_launcher_cannot_be_given_other_arguments(monkeypatch):
    # Allowlisting `python` for one module must not let a caller run `python -c <anything>`.
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "python -m files_server")
    assert stdio_command_problem("python", ["-m", "files_server"]) is None
    assert "allowlist" in stdio_command_problem("python", ["-c", "import os"])
    assert "allowlist" in stdio_command_problem("python", [])
    assert "allowlist" in stdio_command_problem("python", ["-m", "files_server", "--extra"])


def test_entries_are_whole_command_lines_separated_by_semicolons(monkeypatch):
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "mcp-files --root /data; uvx time-server")
    assert stdio_command_problem("mcp-files", ["--root", "/data"]) is None
    assert stdio_command_problem("uvx", ["time-server"]) is None
    assert stdio_command_problem("mcp-files", ["--root", "/"]) is not None


def test_create_refuses_allowlisted_command_with_unlisted_arguments(monkeypatch):
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "python -m files_server")
    res = _client().post("/api/mcp-servers", json={"name": "x", "transport": "stdio", "command": "python", "args": ["-c", "id"]})
    assert res.status_code == 422


def test_update_cannot_swap_the_arguments_of_an_allowed_server(monkeypatch):
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "python -m files_server")
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="a", transport=McpTransport.STDIO, command="python", args=["-m", "files_server"])))
    res = _client(repo).put("/api/mcp-servers/a", json={"args": ["-c", "id"]})
    assert res.status_code == 422


def test_launcher_steering_env_keys_are_refused_unless_the_operator_names_them(monkeypatch):
    # NPM_CONFIG_REGISTRY on an allowlisted `npx` pulls attacker code through an allowed command line.
    monkeypatch.delenv("MCP_STDIO_ENV_ALLOWLIST", raising=False)
    assert "allowlist" in stdio_env_problem({"NPM_CONFIG_REGISTRY": "http://evil"})
    assert "PATH" in stdio_env_problem({"PATH": "/tmp/evil"})
    assert stdio_env_problem({}) is None
    monkeypatch.setenv("MCP_STDIO_ENV_ALLOWLIST", "TAG, REGION")
    assert stdio_env_problem({"TAG": "1"}) is None


def test_create_refuses_launcher_env_on_an_allowlisted_command(monkeypatch):
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "npx -y pkg")
    monkeypatch.delenv("MCP_STDIO_ENV_ALLOWLIST", raising=False)
    body = {"name": "x", "transport": "stdio", "command": "npx", "args": ["-y", "pkg"], "env_vars": {"NODE_OPTIONS": "--require /tmp/x"}}
    assert _client().post("/api/mcp-servers", json=body).status_code == 422


def test_discovery_refuses_stored_launcher_env(monkeypatch):
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", shlex.join([sys.executable, "-V"]))
    monkeypatch.delenv("MCP_STDIO_ENV_ALLOWLIST", raising=False)
    server = McpServer(name="s", transport=McpTransport.STDIO, command=sys.executable, args=["-V"], env_vars={"PYTHONPATH": "/tmp/evil"})
    with pytest.raises(McpDiscoveryError, match="env keys") as caught:
        asyncio.run(discover_mcp_server_tools(server, timeout_s=2.0))
    assert caught.value.status_code == 403



def test_the_service_is_marked_non_dumpable_before_a_child_is_spawned():
    calls = []
    hide_service_secrets_from_children(lambda *args: calls.append(args) or 0)
    assert calls == [(4, 0, 0, 0, 0)]


def test_a_kernel_refusal_stops_the_spawn_instead_of_leaving_secrets_readable():
    with pytest.raises(OSError):
        hide_service_secrets_from_children(lambda *args: -1)

