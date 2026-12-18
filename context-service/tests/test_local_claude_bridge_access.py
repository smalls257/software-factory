"""F-10: the bridge runs the CLI on the host as the operator, so who may reach it must be explicit.

Violation prevented: Silent Fallback. A published default token, a query-string token and an unchecked
Origin each let something other than the operator's own Studio drive a host shell.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from scripts import local_claude_bridge
from scripts._cli_bridge_access import cwd_allowed, origin_allowed, token_problem
from scripts.local_claude_bridge import app

TOKEN = "per-install-random-token"


def _stub_cli(tmp_path: Path) -> Path:
    """A CI runner has no host CLI; without one the bridge answers 503 before it reaches the cwd check under test."""
    stub = tmp_path / "bridge-cli-stub"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    return stub


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv("HOST_CLI_BRIDGE_TOKEN", TOKEN)
    monkeypatch.setenv("CLAUDE_EXECUTABLE", str(_stub_cli(tmp_path)))
    monkeypatch.setenv("HOST_CLI_BRIDGE_ALLOWED_ROOTS", str(tmp_path))
    monkeypatch.delenv("HOST_CLI_BRIDGE_ALLOWED_ORIGINS", raising=False)
    return TestClient(app)


def _denied_status(client: TestClient, url: str, headers: dict[str, str]) -> int:
    with pytest.raises((WebSocketDenialResponse, WebSocketDisconnect)) as exc_info:
        with client.websocket_connect(url, headers=headers):
            pass
    err = exc_info.value
    return err.status_code if isinstance(err, WebSocketDenialResponse) else err.code - 4000


@pytest.mark.parametrize("value", [None, "", "   ", "local-dev-bridge"])
def test_an_unset_or_published_default_token_is_a_startup_problem(monkeypatch, value):
    monkeypatch.delenv("HOST_CLI_BRIDGE_TOKEN", raising=False)
    if value is not None:
        monkeypatch.setenv("HOST_CLI_BRIDGE_TOKEN", value)
    assert token_problem() is not None


def test_a_real_token_is_not_a_problem(client):
    assert token_problem() is None


def test_main_refuses_to_start_without_a_token(monkeypatch):
    monkeypatch.delenv("HOST_CLI_BRIDGE_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        local_claude_bridge.main()


def test_the_published_default_token_no_longer_authenticates(monkeypatch):
    monkeypatch.setenv("HOST_CLI_BRIDGE_TOKEN", "local-dev-bridge")
    response = TestClient(app).get("/v1/models", headers={"X-Bridge-Token": "local-dev-bridge"})
    assert response.status_code == 503


def test_the_token_in_the_query_string_is_refused(client):
    assert _denied_status(client, f"/v1/pty?token={TOKEN}", {}) == 401


def test_a_foreign_browser_origin_is_refused_even_with_the_token(client):
    headers = {"X-Bridge-Token": TOKEN, "Origin": "https://evil.example"}
    assert _denied_status(client, "/v1/pty", headers) == 403


def test_the_studio_origin_passes_the_origin_check(client, tmp_path):
    headers = {"X-Bridge-Token": TOKEN, "Origin": "http://localhost:3000"}
    assert _denied_status(client, "/v1/pty?cwd=/definitely/not/allowed", headers) == 400


def test_pty_cwd_outside_the_allowed_roots_is_refused(client):
    assert _denied_status(client, "/v1/pty?cwd=/etc", {"X-Bridge-Token": TOKEN}) == 400


def test_chat_cwd_outside_the_allowed_roots_is_refused(client):
    response = client.post("/v1/chat", json={"message": "hi", "cwd": "/etc"}, headers={"X-Bridge-Token": TOKEN})
    assert response.status_code == 400


def test_cwd_check_resolves_symlinks_and_dotdot(monkeypatch, tmp_path):
    monkeypatch.setenv("HOST_CLI_BRIDGE_ALLOWED_ROOTS", str(tmp_path))
    (tmp_path / "ok").mkdir()
    assert cwd_allowed(str(tmp_path / "ok"))
    assert not cwd_allowed(str(tmp_path / "ok" / ".." / ".."))


def test_origin_allowlist_is_overridable_and_absent_origin_is_a_non_browser_client(monkeypatch):
    assert origin_allowed(None)
    monkeypatch.setenv("HOST_CLI_BRIDGE_ALLOWED_ORIGINS", "http://studio.internal:8080")
    assert origin_allowed("http://studio.internal:8080")
    assert not origin_allowed("http://localhost:3000")
