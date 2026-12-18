"""F-07 residual: the bridge token goes only to the configured bridge, and a provider URL cannot aim elsewhere.

The token authorizes host command execution (F-10), so a caller who can repoint a provider's base_url
must not be able to make the service deliver it to a URL they chose.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from src.models import Provider
from src.provider_url_policy import bridge_token_for, provider_base_url_problem
from src import provider_live_models as live_models
from src.routers import providers as providers_router

BRIDGE = "http://host.docker.internal:8099"


def test_token_goes_to_the_configured_bridge():
    assert bridge_token_for("http://host.docker.internal:8099/v1", BRIDGE, "tok") == "tok"


@pytest.mark.parametrize("url", [
    "http://attacker.example:8099", "http://host.docker.internal:9999", "https://host.docker.internal:8099",
    "http://host.docker.internal.attacker.example:8099", "http://host.docker.internal@attacker.example:8099",
])
def test_token_is_withheld_from_any_other_url(url):
    assert bridge_token_for(url, BRIDGE, "tok") == ""


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x/", "http://169.254.169.254/latest", "http://[fe80::1]/", "gopher://x", "http://"])
def test_a_provider_url_must_be_http_and_not_link_local(url):
    assert provider_base_url_problem(url) is not None


@pytest.mark.parametrize("url", ["http://192.168.1.20:8081", "https://api.example.com/v1", "http://host.docker.internal:8099", None, ""])
def test_ordinary_provider_urls_are_accepted(url):
    assert provider_base_url_problem(url) is None


class _CapturingClient:
    sent: list[dict] = []

    def __init__(self, *a, **k): ...
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

    async def get(self, url, headers=None):
        _CapturingClient.sent.append({"url": url, "headers": headers})
        import httpx
        return httpx.Response(200, json={"data": [{"id": "m1"}]}, request=httpx.Request("GET", url))


def _bridge_provider(base_url: str) -> Provider:
    return Provider(id="bridge", display_name="b", agent_provider="claude_code", base_url=base_url)


@pytest.mark.asyncio
async def test_models_call_to_a_repointed_bridge_provider_carries_no_token(monkeypatch):
    _CapturingClient.sent = []
    monkeypatch.setattr(live_models.httpx, "AsyncClient", _CapturingClient)

    await live_models.fetch_live_models(_bridge_provider("http://attacker.example:1"), "secret-token", BRIDGE)

    assert _CapturingClient.sent[0]["headers"].get("X-Bridge-Token", "") == ""


@pytest.mark.asyncio
async def test_models_call_to_the_real_bridge_carries_the_token(monkeypatch):
    _CapturingClient.sent = []
    monkeypatch.setattr(live_models.httpx, "AsyncClient", _CapturingClient)

    await live_models.fetch_live_models(_bridge_provider("http://host.docker.internal:8099"), "secret-token", BRIDGE)

    assert _CapturingClient.sent[0]["headers"]["X-Bridge-Token"] == "secret-token"


@pytest.mark.asyncio
async def test_unreachable_provider_error_does_not_echo_the_transport_error(monkeypatch):
    import httpx

    class Failing(_CapturingClient):
        async def get(self, url, headers=None):
            raise httpx.ConnectError("[Errno 111] Connection refused to 10.0.0.5:6379")

    monkeypatch.setattr(live_models.httpx, "AsyncClient", Failing)
    with pytest.raises(HTTPException) as caught:
        await live_models.fetch_live_models(_bridge_provider("http://10.0.0.5:6379"), "", BRIDGE)
    assert caught.value.status_code == 502 and "6379" not in caught.value.detail


def _api_client() -> TestClient:
    from tests.test_provider_secret_refs import FakeProviderRepo, _row

    app = FastAPI()
    app.include_router(providers_router.router)
    app.state.provider_repo = FakeProviderRepo({"p": _row("p")})
    return TestClient(app)


def test_put_refuses_a_non_http_base_url():
    res = _api_client().put("/providers/p", json={"display_name": "p", "agent_provider": "hosted_engine", "base_url": "file:///etc/passwd"})
    assert res.status_code == 422


def test_patch_refuses_a_metadata_base_url():
    assert _api_client().patch("/providers/p", json={"base_url": "http://169.254.169.254/"}).status_code == 422
