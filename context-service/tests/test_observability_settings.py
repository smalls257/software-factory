"""Router and repository tests for /api/platform-settings/observability."""

from __future__ import annotations

import json
import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.implementations.platform_settings_repository import PlatformSettingsRepository
from src.routers import platform_settings as platform_settings_router


class StubPool:
    """In-memory stand-in for asyncpg.Pool over platform_settings."""

    def __init__(self, initial: dict[str, str | None] | None = None) -> None:
        self._store: dict[str, str | None] = dict(initial or {})

    async def fetchrow(self, query: str, key: str):
        if key in self._store:
            return {"value": self._store[key]}
        return None

    async def execute(self, query: str, key: str, value: str | None):
        self._store[key] = value


class StubLoopRepo:
    async def get_loop_version(self, name: str, namespace: str = "local", version: int | None = None):
        return None


def _make_app(
    pool: StubPool | None = None,
    transport: httpx.MockTransport | None = None,
) -> FastAPI:
    app = FastAPI()
    app.include_router(platform_settings_router.router)
    app.state.db_pool = pool or StubPool()
    app.state.loop_repo = StubLoopRepo()
    if transport is not None:
        app.state.platform_settings_repo = PlatformSettingsRepository(
            app.state.db_pool,
            http_client=httpx.AsyncClient(transport=transport, timeout=5.0),
        )
    return app


@pytest.mark.timeout(5)  # In-memory TestClient only; 5s bounds any accidental hang.
def test_get_observability_returns_defaults_when_unset():
    with TestClient(_make_app()) as client:
        resp = client.get("/api/platform-settings/observability")
    assert resp.status_code == 200
    assert resp.json() == {
        "log_level": "INFO",
        "log_format": "text",
        "log_to_file": False,
        "log_file_path": "/tmp/factory-worker.log",
        "log_retention_days": 14,
        "langfuse_enabled": False,
        "langfuse_base_url": "http://langfuse:3000",
        "langfuse_public_key_secret": "LANGFUSE_PUBLIC_KEY",
        "langfuse_secret_key_secret": "LANGFUSE_SECRET_KEY",
    }


@pytest.mark.timeout(5)
def test_get_observability_merges_partial_stored_json_onto_defaults():
    pool = StubPool({"observability": json.dumps({"log_level": "DEBUG", "langfuse_enabled": True})})
    with TestClient(_make_app(pool=pool)) as client:
        resp = client.get("/api/platform-settings/observability")
    assert resp.status_code == 200
    body = resp.json()
    assert body["log_level"] == "DEBUG"
    assert body["langfuse_enabled"] is True
    assert body["log_format"] == "text"
    assert body["log_retention_days"] == 14


@pytest.mark.timeout(5)
def test_put_observability_persists_and_round_trips():
    pool = StubPool()
    payload = {
        "log_level": "WARNING",
        "log_format": "json",
        "log_to_file": True,
        "log_file_path": "/var/log/factory/worker.log",
        "log_retention_days": 30,
        "langfuse_enabled": True,
        "langfuse_base_url": "http://langfuse.internal:3000",
        "langfuse_public_key_secret": "LF_PUB",
        "langfuse_secret_key_secret": "LF_SEC",
    }
    with TestClient(_make_app(pool=pool)) as client:
        put_resp = client.put("/api/platform-settings/observability", json=payload)
        assert put_resp.status_code == 200
        assert put_resp.json() == payload

        get_resp = client.get("/api/platform-settings/observability")
        assert get_resp.status_code == 200
        assert get_resp.json() == payload
    assert json.loads(pool._store["observability"] or "{}") == payload


@pytest.mark.timeout(5)
@pytest.mark.parametrize(
    "bad_patch",
    [
        {"log_level": "TRACE"},
        {"log_format": "xml"},
        {"log_retention_days": 0},
    ],
)
def test_put_observability_rejects_invalid_values_with_422(bad_patch):
    with TestClient(_make_app()) as client:
        resp = client.put("/api/platform-settings/observability", json=bad_patch)
    assert resp.status_code == 422


@pytest.mark.asyncio
@pytest.mark.timeout(5)
async def test_repository_logs_error_on_corrupt_observability_json(caplog):
    repo = PlatformSettingsRepository(StubPool({"observability": "{not-json"}))
    with caplog.at_level(logging.ERROR, logger="src.implementations.platform_settings_repository"):
        with pytest.raises(ValueError):
            await repo.get_observability()
    assert any("Corrupt observability settings JSON" in r.message for r in caplog.records)
