"""The Langfuse connection test refuses unsafe targets, and checks them without stalling the event loop.

Violation prevented: Silent Fallback (an unresolved name treated as 'nothing to refuse') and Computational
Friction (a blocking DNS lookup on the loop that serves every other request).
"""
from __future__ import annotations

import json
import socket
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from src import probe_target_policy as policy
from src.implementations import platform_settings_repository as repository_module
from src.implementations.platform_settings_repository import PlatformSettingsRepository
from src.probe_target_policy import ProbeRefused
from tests.test_observability_settings import StubPool, _make_app


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """Every name resolves to one public address, so these tests need no network and a failed lookup is its own test."""
    answer = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
    monkeypatch.setattr(policy.socket, "getaddrinfo", lambda *args, **kwargs: answer)


def _test_langfuse(handler, base_url: str | None, pool: StubPool | None = None) -> httpx.Response:
    app = _make_app(pool=pool, transport=httpx.MockTransport(handler))
    body = {"base_url": base_url} if base_url else None
    with TestClient(app) as client:
        return client.post("/api/platform-settings/observability/test-langfuse", json=body)


def _recorded(seen: list[str], status_for_path: dict[str, int], default: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(status_for_path.get(request.url.path, default))
    return handler


@pytest.mark.timeout(5)
def test_test_langfuse_refuses_the_metadata_address_without_sending_a_request():
    seen: list[str] = []
    resp = _test_langfuse(_recorded(seen, {}), "http://169.254.169.254")
    assert resp.status_code == 200 and resp.json()["ok"] is False
    assert "never probed" in resp.json()["detail"]
    assert seen == []


@pytest.mark.timeout(5)
def test_test_langfuse_succeeds_on_health_200():
    seen: list[str] = []
    resp = _test_langfuse(_recorded(seen, {}), "http://langfuse.test:3000/")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "status_code": 200, "detail": "Langfuse healthy (HTTP 200)",
                           "checked_url": "http://langfuse.test:3000/api/public/health"}
    assert seen == ["http://langfuse.test:3000/api/public/health"]


@pytest.mark.timeout(5)
def test_test_langfuse_falls_back_to_otel_traces_when_health_returns_404():
    seen: list[str] = []
    statuses = {"/api/public/health": 404, "/api/public/otel/v1/traces": 401}
    data = _test_langfuse(_recorded(seen, statuses, default=500), "http://langfuse.test:3000").json()
    assert (data["ok"], data["status_code"]) == (True, 401)
    assert data["checked_url"] == "http://langfuse.test:3000/api/public/otel/v1/traces"
    assert seen == ["http://langfuse.test:3000/api/public/health", "http://langfuse.test:3000/api/public/otel/v1/traces"]


@pytest.mark.timeout(5)
def test_test_langfuse_uses_stored_base_url_when_body_omitted():
    pool = StubPool({"observability": json.dumps({"langfuse_base_url": "http://stored-lf:3000"})})
    resp = _test_langfuse(_recorded([], {}), None, pool=pool)
    assert resp.status_code == 200 and resp.json()["ok"] is True
    assert resp.json()["checked_url"] == "http://stored-lf:3000/api/public/health"


@pytest.mark.timeout(5)
def test_test_langfuse_reports_a_connection_error_without_crashing():
    def refuse(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    data = _test_langfuse(refuse, "http://down-lf:3000").json()
    assert (data["ok"], data["status_code"]) == (False, None)
    assert "ConnectError" in data["detail"] and data["checked_url"] == "http://down-lf:3000/api/public/health"


@pytest.mark.timeout(5)
def test_test_langfuse_reports_a_503_as_not_ok():
    data = _test_langfuse(_recorded([], {}, default=503), "http://degraded-lf:3000").json()
    assert (data["ok"], data["status_code"]) == (False, 503)


@pytest.mark.asyncio
async def test_the_target_is_checked_off_the_event_loop_thread(monkeypatch):
    checked_on: list[threading.Thread] = []

    def record_thread(url, allowed_hosts):
        checked_on.append(threading.current_thread())
        return ProbeRefused("recorded")

    monkeypatch.setattr(repository_module, "check_probe_url", record_thread)
    await PlatformSettingsRepository(StubPool()).test_langfuse("http://langfuse.example")
    assert checked_on and checked_on[0] is not threading.main_thread()
