"""MCP servers keep `secret://` references in env_vars and headers; the `***` echo is gone."""
from __future__ import annotations

import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models import McpServer, McpTransport
from src.routers.mcp_servers import router
from tests.test_mcp_server_repository import FakeMcpServerRepository
from tests.test_tool_repository import FakeToolRepository

SENTINEL = "sentinel-0123456789abcdef0123456789abcdef"


def _client(repo=None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.state.mcp_server_repo = repo or FakeMcpServerRepository()
    app.state.tool_repo = FakeToolRepository()
    return TestClient(app)


def _create(client, **extra):
    return client.post("/api/mcp-servers", json={"name": "gh", "transport": "sse", "url": "http://x", **extra})


def test_create_with_a_literal_header_is_refused_without_echoing_it():
    res = _create(_client(), headers={"Authorization": f"Bearer {SENTINEL}"})
    assert res.status_code == 422
    assert "Authorization" in res.text and SENTINEL not in res.text


def test_create_with_a_literal_env_value_is_refused():
    assert _create(_client(), env_vars={"GITHUB_TOKEN": SENTINEL}).status_code == 422


def test_create_with_references_stores_and_returns_them():
    res = _create(_client(), headers={"Authorization": "secret://gh_auth"}, env_vars={"GITHUB_TOKEN": "secret://gh_token"})
    assert res.status_code == 201
    assert res.json()["headers"] == {"Authorization": "secret://gh_auth"}
    assert res.json()["env_vars"] == {"GITHUB_TOKEN": "secret://gh_token"}


def test_the_masked_echo_is_no_longer_accepted():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="gh", transport=McpTransport.SSE, env_vars={"GITHUB_TOKEN": "secret://gh_token"})))
    res = _client(repo).put("/api/mcp-servers/gh", json={"env_vars": {"GITHUB_TOKEN": "***"}})
    assert res.status_code == 422 and "secret://" in res.text


def test_a_literal_written_around_the_api_is_never_returned():
    repo = FakeMcpServerRepository()
    asyncio.run(repo.create(McpServer(name="gh", transport=McpTransport.SSE,
                                      env_vars={"GITHUB_TOKEN": SENTINEL}, headers={"Authorization": SENTINEL})))
    client = _client(repo)
    for res in (client.get("/api/mcp-servers"), client.get("/api/mcp-servers/gh")):
        assert SENTINEL not in res.text
    assert client.get("/api/mcp-servers/gh").json()["env_vars"] == {"GITHUB_TOKEN": "secret://mcp_gh_github_token"}
