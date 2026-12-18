from __future__ import annotations

import asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models import ToolDef
from src.routers.tools import router
from tests.test_tool_repository import FakeToolRepository


def _make_app(repo=None):
    app = FastAPI()
    app.include_router(router)
    app.state.tool_repo = repo or FakeToolRepository()
    app.state.catalog_repo = None
    app.state.mcp_server_repo = None
    return app


def test_list_empty():
    client = TestClient(_make_app())
    res = client.get("/api/tools")
    assert res.status_code == 200
    assert res.json() == []


def test_create_tool():
    client = TestClient(_make_app())
    res = client.post("/api/tools", json={
        "name": "submit_review",
        "server_id": "abc-123",
        "description": "Review tool",
        "permission_schema": {"allowed_scopes": {"type": "array"}},
    })
    assert res.status_code == 201
    data = res.json()
    assert data["name"] == "submit_review"
    assert data["server_id"] == "abc-123"


def test_create_duplicate_returns_409():
    repo = FakeToolRepository()
    asyncio.run(repo.create(ToolDef(name="git", server_id="s1")))
    client = TestClient(_make_app(repo))
    res = client.post("/api/tools", json={"name": "git", "server_id": "s1"})
    assert res.status_code == 409


def test_get_tool():
    repo = FakeToolRepository()
    asyncio.run(repo.create(ToolDef(name="git", server_id="s1")))
    client = TestClient(_make_app(repo))
    res = client.get("/api/tools/git")
    assert res.status_code == 200
    assert res.json()["name"] == "git"


def test_get_nonexistent_returns_404():
    client = TestClient(_make_app())
    res = client.get("/api/tools/ghost")
    assert res.status_code == 404


def test_update_tool():
    repo = FakeToolRepository()
    asyncio.run(repo.create(ToolDef(name="git", server_id="s1")))
    client = TestClient(_make_app(repo))
    res = client.put("/api/tools/git", json={"description": "Git ops"})
    assert res.status_code == 200
    assert res.json()["description"] == "Git ops"


def test_delete_tool():
    repo = FakeToolRepository()
    asyncio.run(repo.create(ToolDef(name="git", server_id="s1")))
    client = TestClient(_make_app(repo))
    res = client.delete("/api/tools/git")
    assert res.status_code == 204


def test_list_filter_by_server():
    repo = FakeToolRepository()
    asyncio.run(repo.create(ToolDef(name="tool_a", server_id="s1")))
    asyncio.run(repo.create(ToolDef(name="tool_b", server_id="s2")))
    client = TestClient(_make_app(repo))
    res = client.get("/api/tools?server_id=s1")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    assert data[0]["name"] == "tool_a"


def _two_servers_with_search():
    repo = FakeToolRepository()
    asyncio.run(repo.create(ToolDef(name="search", server_id="s1", description="one")))
    asyncio.run(repo.create(ToolDef(name="search", server_id="s2", description="two")))
    return repo, TestClient(_make_app(repo))


def test_same_name_on_two_servers_needs_server_id_to_address_one():
    repo, client = _two_servers_with_search()

    assert client.get("/api/tools/search").status_code == 409
    res = client.put("/api/tools/search?server_id=s2", json={"description": "changed"})

    assert res.status_code == 200 and res.json()["server_id"] == "s2"
    assert {t.description for t in asyncio.run(repo.list_all())} == {"one", "changed"}


def test_create_same_name_on_another_server_is_allowed_but_not_twice_on_one():
    client = TestClient(_make_app())
    assert client.post("/api/tools", json={"name": "search", "server_id": "s1"}).status_code == 201
    assert client.post("/api/tools", json={"name": "search", "server_id": "s2"}).status_code == 201
    assert client.post("/api/tools", json={"name": "search", "server_id": "s1"}).status_code == 409


def test_delete_deactivates_only_the_addressed_tool():
    repo, client = _two_servers_with_search()

    assert client.delete("/api/tools/search?server_id=s1").status_code == 204

    assert [t.server_id for t in asyncio.run(repo.list_all(is_active=True))] == ["s2"]
