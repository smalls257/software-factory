"""Tests for the built-in CLI provider row (shipped by migration 058) and GET /providers/{id}/auth-status."""
from __future__ import annotations

import sys
import textwrap
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts.local_claude_bridge import app as bridge_app
from src.implementations.provider_auth_probe import HttpProviderAuthProbe
from src.models import Provider, ProviderModelEntry
from src.routers.providers import get_provider_auth_probe, router

class FakeProviderRepo:
    def __init__(self, initial: dict[str, dict] | None = None) -> None:
        self.rows: dict[str, dict] = dict(initial or {})

    async def get_provider(self, id: str):
        return self.rows.get(id)

    async def list_providers(self):
        return list(self.rows.values())

    async def upsert_provider(self, id: str, data: dict) -> None:
        existing = self.rows.get(id, {})
        self.rows[id] = {
            "id": id,
            "display_name": data["display_name"],
            "agent_provider": data["agent_provider"],
            "base_url": data.get("base_url"),
            "env_vars": dict(data.get("env_vars", {})),
            "available_models": list(data.get("available_models", [])),
            "engines": dict(data.get("engines") or {}),
            "is_default": bool(data.get("is_default", False)),
            "is_active": bool(data.get("is_active", True)),
            "created_at": existing.get("created_at"),
            "updated_at": existing.get("updated_at"),
        }


async def _install_built_in_row(repo: FakeProviderRepo) -> None:
    """Stand in for migration 058, which is what ships this row; the values mirror its INSERT."""
    await repo.upsert_provider("claude-code", {
        "display_name": "Local & Codespace CLI (Enterprise SSO)",
        "agent_provider": "claude_code",
        "base_url": "http://host.docker.internal:8099",
        "env_vars": {"FACTORY_AUTH_MODE": "ambient_sso"},
        "available_models": [{"id": m, "context_window": 200000} for m in ("sonnet", "opus", "haiku")],
        "engines": {"cli": {"env_vars": {}, "bin": "claude"}},
    })


def _make_fake_claude(tmp_path: Path) -> Path:
    script = tmp_path / "fake_claude_cli"
    script.write_text(
        textwrap.dedent(
            f"""\
            #!{sys.executable}
            import sys
            if "--version" in sys.argv:
                print("2.1.99 (Claude Code)")
                sys.exit(0)
            sys.exit(0)
            """
        ),
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def _build_app(repo: FakeProviderRepo, probe: HttpProviderAuthProbe) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.state.provider_repo = repo
    app.dependency_overrides[get_provider_auth_probe] = lambda: probe
    return app


@pytest.mark.asyncio
async def test_auth_status_probes_live_bridge_and_reports_cli_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_cli = _make_fake_claude(tmp_path)
    monkeypatch.setenv("CLAUDE_EXECUTABLE", str(fake_cli))
    monkeypatch.setenv("HOST_CLI_BRIDGE_TOKEN", "shared-loopback-token")

    repo = FakeProviderRepo()
    await _install_built_in_row(repo)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=bridge_app)) as asgi_client:
        probe = HttpProviderAuthProbe(client=asgi_client)
        app = _build_app(repo, probe)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://context-test"
        ) as api_client:
            resp = await api_client.get("/providers/claude-code/auth-status")

    assert resp.status_code == 200
    body = resp.json()
    assert body["provider_id"] == "claude-code"
    assert body["auth_mode"] == "ambient_sso"
    assert body["bridge_reachable"] is True
    assert body["cli_installed"] is True
    assert body["version"] == "2.1.99 (Claude Code)"
    assert body["codespaces_sso_ready"] is True


@pytest.mark.asyncio
async def test_auth_status_handles_missing_cli_unreachable_bridge_standard_and_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLAUDE_EXECUTABLE", "/nonexistent/claude-cli")
    monkeypatch.setenv("HOST_CLI_BRIDGE_TOKEN", "shared-loopback-token")

    repo = FakeProviderRepo({
        "local-llama": {
            "id": "local-llama",
            "display_name": "Local Llama",
            "agent_provider": "openai",
            "base_url": "http://localhost:8081",
            "env_vars": {"OPENAI_API_KEY": "local"},
            "available_models": [],
            "engines": {},
            "is_default": True,
            "is_active": True,
            "created_at": None,
            "updated_at": None,
        }
    })
    await _install_built_in_row(repo)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=bridge_app)) as asgi_client:
        probe = HttpProviderAuthProbe(client=asgi_client)
        app = _build_app(repo, probe)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://context-test"
        ) as api_client:
            missing_cli_resp = await api_client.get("/providers/claude-code/auth-status")
            standard_resp = await api_client.get("/providers/local-llama/auth-status")
            not_found_resp = await api_client.get("/providers/does-not-exist/auth-status")

    assert missing_cli_resp.status_code == 200
    assert missing_cli_resp.json()["bridge_reachable"] is True
    assert missing_cli_resp.json()["cli_installed"] is False
    assert missing_cli_resp.json()["version"] is None
    assert missing_cli_resp.json()["codespaces_sso_ready"] is True

    assert standard_resp.status_code == 200
    assert standard_resp.json()["provider_id"] == "local-llama"
    assert standard_resp.json()["bridge_reachable"] is False
    assert standard_resp.json()["codespaces_sso_ready"] is False
    assert standard_resp.json()["has_base_url"] is True

    assert not_found_resp.status_code == 404

    def _raise_connect_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("bridge offline", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_raise_connect_error)) as down_client:
        down_probe = HttpProviderAuthProbe(client=down_client)
        down_app = _build_app(repo, down_probe)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=down_app), base_url="http://context-test"
        ) as api_client:
            offline_resp = await api_client.get("/providers/claude-code/auth-status")

    assert offline_resp.status_code == 200
    assert offline_resp.json()["bridge_reachable"] is False
    assert offline_resp.json()["cli_installed"] is False
    assert offline_resp.json()["codespaces_sso_ready"] is True


@pytest.mark.asyncio
async def test_claude_code_models_refresh_sends_bridge_token_and_preserves_200k_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOST_CLI_BRIDGE_TOKEN", "refresh-secret-token")
    repo = FakeProviderRepo()
    await _install_built_in_row(repo)

    app = FastAPI()
    app.include_router(router)
    app.state.provider_repo = repo

    real_async_client = httpx.AsyncClient

    def _bridge_client_factory(*args, **kwargs) -> httpx.AsyncClient:
        return real_async_client(transport=httpx.ASGITransport(app=bridge_app))

    client = TestClient(app)
    with patch("src.provider_live_models.httpx.AsyncClient", side_effect=_bridge_client_factory):
        resp = client.post("/providers/claude-code/models/refresh")

    assert resp.status_code == 200
    refreshed = Provider(**resp.json())
    assert refreshed.available_models == [
        ProviderModelEntry(id="haiku", context_window=200000),
        ProviderModelEntry(id="opus", context_window=200000),
        ProviderModelEntry(id="sonnet", context_window=200000),
    ]
