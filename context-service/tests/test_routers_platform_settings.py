"""Router tests for /api/platform-settings endpoints.

Uses an in-memory store for platform_settings and a stub Loops registry wired
via app.state, because the handlers pull their collaborators from app.state
directly.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.routers import platform_settings as platform_settings_router


class StubPool:
    """In-memory stand-in for asyncpg.Pool that handles platform_settings."""

    def __init__(self) -> None:
        self._store: dict[str, str | None] = {}

    async def fetchrow(self, query: str, key: str):
        if key in self._store:
            return {"value": self._store[key]}
        return None

    async def execute(self, query: str, key: str, value: str | None):
        self._store[key] = value


class StubLoopRepo:
    def __init__(self, published: set[str]) -> None:
        self._published = published

    async def get_loop_version(self, name: str, namespace: str = "local", version: int | None = None):
        return {"name": name, "version": 1} if name in self._published else None


def _make_app(published: set[str]) -> FastAPI:
    app = FastAPI()
    app.include_router(platform_settings_router.router)
    app.state.db_pool = StubPool()
    app.state.loop_repo = StubLoopRepo(published)
    return app


@pytest.fixture
def client():
    with TestClient(_make_app({"the-default"})) as c:
        yield c


def test_get_default_initially_null(client):
    r = client.get("/api/platform-settings/default-loop-template")
    assert r.status_code == 200
    assert r.json() == {"name": None}


def test_set_default_to_unknown_loop_rejects(client):
    r = client.put(
        "/api/platform-settings/default-loop-template",
        json={"name": "nonexistent"},
    )
    assert r.status_code == 422


def test_set_default_round_trip(client):
    r = client.put(
        "/api/platform-settings/default-loop-template",
        json={"name": "the-default"},
    )
    assert r.status_code == 200
    g = client.get("/api/platform-settings/default-loop-template")
    assert g.json() == {"name": "the-default"}


def test_clear_default(client):
    client.put("/api/platform-settings/default-loop-template", json={"name": None})
    g = client.get("/api/platform-settings/default-loop-template")
    assert g.json() == {"name": None}
