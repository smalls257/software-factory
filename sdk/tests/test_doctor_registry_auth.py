"""The provider registry sits behind context-service's API-key gate, so
doctor must send the key or every probe reads as "registry unreachable"."""

import httpx

from factory_sdk import doctor


def _capture_get(captured):
    def fake_get(url, timeout, headers=None, params=None):
        captured["headers"] = headers or {}
        return httpx.Response(200, json=[], request=httpx.Request("GET", url))
    return fake_get


def test_fetch_providers_sends_context_service_api_key(monkeypatch):
    captured = {}
    monkeypatch.setattr(httpx, "get", _capture_get(captured))
    doctor.probe_llm_provider(
        env={"FACTORY_CONTEXT_SERVICE_URL": "http://reg", "CONTEXT_SERVICE_API_KEY": "k-123"},
        check_url=lambda _url: True,
    )
    assert captured["headers"].get("X-Api-Key") == "k-123"
