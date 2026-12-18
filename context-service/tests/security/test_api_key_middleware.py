"""Hermetic tests for the context-service default-deny X-Api-Key gate.

No DB, no network — the middleware is a pure request filter (Airplane Test).
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.security.api_key import ApiKeyAuthMiddleware


def _app(expected_key: str | None) -> TestClient:
    app = FastAPI()
    app.add_middleware(ApiKeyAuthMiddleware, expected_key=expected_key)

    @app.get("/api/sources")
    def _list():
        return {"ok": True}

    @app.get("/health")
    def _health():
        return {"status": "ok"}

    @app.get("/api/catalog")
    def _catalog():
        return {"ok": True}

    return TestClient(app)


def test_authed_route_without_key_is_401():
    client = _app("s3cret")
    res = client.get("/api/sources")
    assert res.status_code == 401


def test_authed_route_with_valid_key_is_200():
    client = _app("s3cret")
    res = client.get("/api/sources", headers={"X-Api-Key": "s3cret"})
    assert res.status_code == 200


def test_authed_route_with_wrong_key_is_401():
    client = _app("s3cret")
    res = client.get("/api/sources", headers={"X-Api-Key": "nope"})
    assert res.status_code == 401


def test_health_is_public():
    client = _app("s3cret")
    assert client.get("/health").status_code == 200


_FORMER_PUBLIC_PREFIXES = (
    "/agents", "/providers", "/memories", "/context", "/extract",
    "/api/catalog", "/api/state-fields", "/api/tools", "/api/mcp-servers",
    "/api/platform-settings",
)


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("prefix", _FORMER_PUBLIC_PREFIXES)
def test_former_public_prefix_without_key_is_401(prefix, method):
    client = _app("s3cret")
    assert client.request(method, prefix).status_code == 401


def test_unconfigured_key_fails_closed_503():
    client = _app(None)
    res = client.get("/api/sources")
    assert res.status_code == 503
