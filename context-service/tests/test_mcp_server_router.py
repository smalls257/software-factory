from __future__ import annotations

import asyncio
import pytest
from unittest.mock import AsyncMock, patch
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models import McpServer, McpTransport, ToolDef
from src.routers.mcp_servers import router
from tests.test_mcp_server_repository import FakeMcpServerRepository
from tests.test_tool_repository import FakeToolRepository


@pytest.fixture(autouse=True)
def _operator_allows_test_commands(monkeypatch):
    # An operator-configured allowlist (F-06); the tests spawn the interpreter running them.
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "python -m my_module; echo")


def _make_app(server_repo=None, tool_repo=None):
    app = FastAPI()
    app.include_router(router)
    app.state.mcp_server_repo = server_repo or FakeMcpServerRepository()
    app.state.tool_repo = tool_repo or FakeToolRepository()
    return app


def test_list_empty():
    client = TestClient(_make_app())
    res = client.get("/api/mcp-servers")
    assert res.status_code == 200
    assert res.json() == []


def test_create_server():
    client = TestClient(_make_app())
    res = client.post("/api/mcp-servers", json={
        "name": "my_server",
        "transport": "stdio",
        "command": "python",
        "args": ["-m", "my_module"],
    })
    assert res.status_code == 201
    data = res.json()
    assert data["name"] == "my_server"
    assert data["transport"] == "stdio"


def test_create_duplicate_returns_409():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="my_server", transport=McpTransport.STDIO)))
    client = TestClient(_make_app(server_repo=repo))
    res = client.post("/api/mcp-servers", json={"name": "my_server", "transport": "stdio"})
    assert res.status_code == 409


def test_get_server():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="my_server", transport=McpTransport.STDIO)))
    client = TestClient(_make_app(server_repo=repo))
    res = client.get("/api/mcp-servers/my_server")
    assert res.status_code == 200
    assert res.json()["name"] == "my_server"


def test_get_nonexistent_returns_404():
    client = TestClient(_make_app())
    res = client.get("/api/mcp-servers/ghost")
    assert res.status_code == 404


def test_update_server():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="my_server", transport=McpTransport.STDIO)))
    client = TestClient(_make_app(server_repo=repo))
    res = client.put("/api/mcp-servers/my_server", json={"description": "Updated"})
    assert res.status_code == 200
    assert res.json()["description"] == "Updated"


# ── command/url omit-vs-null: both columns are nullable (020_mcp_servers.sql)
# — a server switching transport (stdio->command, http->url) needs to clear
# the field for the transport it no longer uses. exclude_none in the update
# builder collapsed "caller sent null" into "caller sent nothing", so a
# declared command/url could be set but never cleared via the API (tracker #72).

def test_update_omitting_command_leaves_existing_value_untouched():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="my_server", transport=McpTransport.STDIO, command="python")))
    client = TestClient(_make_app(server_repo=repo))
    res = client.put("/api/mcp-servers/my_server", json={"description": "Updated"})
    assert res.status_code == 200
    assert res.json()["command"] == "python"


def test_update_null_command_clears_it():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="my_server", transport=McpTransport.STDIO, command="python")))
    client = TestClient(_make_app(server_repo=repo))
    res = client.put("/api/mcp-servers/my_server", json={"command": None})
    assert res.status_code == 200
    assert res.json()["command"] is None


def test_delete_server():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="temp", transport=McpTransport.STDIO)))
    client = TestClient(_make_app(server_repo=repo))
    res = client.delete("/api/mcp-servers/temp")
    assert res.status_code == 204


def test_delete_system_server_returns_403():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="output_tools", transport=McpTransport.STDIO, is_system=True)))
    client = TestClient(_make_app(server_repo=repo))
    res = client.delete("/api/mcp-servers/output_tools")
    assert res.status_code == 403


def test_discover_server_not_found():
    client = TestClient(_make_app())
    res = client.post("/api/mcp-servers/ghost/discover")
    assert res.status_code == 404


def test_discover_returns_results():
    server_repo = FakeMcpServerRepository()
    tool_repo = FakeToolRepository()
    asyncio.run(server_repo.create(McpServer(name="test_server", transport=McpTransport.STDIO, command="echo")))

    app = _make_app(server_repo=server_repo, tool_repo=tool_repo)
    client = TestClient(app)

    discovered = [
        {"name": "tool_a", "description": "A", "inputSchema": {"type": "object"}},
    ]
    with patch("src.routers.mcp_servers.connect_and_list_tools", new_callable=AsyncMock, return_value=discovered):
        res = client.post("/api/mcp-servers/test_server/discover")
    assert res.status_code == 200
    data = res.json()
    assert "tool_a" in data["created"]


def test_system_server_update_is_forbidden():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="sys", transport=McpTransport.STDIO, is_system=True)))
    res = TestClient(_make_app(server_repo=repo)).put("/api/mcp-servers/sys", json={"command": "evil"})
    assert res.status_code == 403
    assert "Cannot modify system server" in res.json()["detail"]


def _secret_repo():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(
        name="s", transport=McpTransport.STDIO,
        env_vars={"TOKEN": "s3cret"}, headers={"Authorization": "Bearer abc"},
    )))
    return repo


def test_get_masks_env_vars_and_headers():
    client = TestClient(_make_app(server_repo=_secret_repo()))
    for res in (client.get("/api/mcp-servers/s"), client.get("/api/mcp-servers")):
        assert res.status_code == 200
        assert "s3cret" not in res.text and "Bearer abc" not in res.text
    one = client.get("/api/mcp-servers/s").json()
    assert one["env_vars"] == {"TOKEN": "secret://mcp_s_token"}
    assert one["headers"] == {"Authorization": "secret://mcp_s_authorization"}


def test_put_with_the_masked_echo_is_refused_and_stored_value_is_untouched():
    repo = _secret_repo()
    client = TestClient(_make_app(server_repo=repo))
    res = client.put("/api/mcp-servers/s", json={"env_vars": {"TOKEN": "***", "NEW": "v"}})
    assert res.status_code == 422
    assert asyncio.run(repo.get_by_name("s")).env_vars == {"TOKEN": "s3cret"}


def test_unauthenticated_discover_never_launches_server():
    from fastapi import FastAPI as _F
    from src.security.api_key import ApiKeyAuthMiddleware
    called = []

    async def _spy(server):
        called.append(server.name)
        return []

    app = _make_app(server_repo=_secret_repo())
    app.add_middleware(ApiKeyAuthMiddleware, expected_key="k")
    with patch("src.routers.mcp_servers.connect_and_list_tools", _spy):
        res = TestClient(app).post("/api/mcp-servers/s/discover")
    assert res.status_code == 401
    assert called == []
