"""The factory attaches the context-service X-Api-Key header on outbound
context-service calls, mirroring _orchestrator_auth."""

from factory._context_service_auth import context_service_auth_headers


def test_headers_empty_when_key_unset(monkeypatch):
    monkeypatch.delenv("CONTEXT_SERVICE_API_KEY", raising=False)
    assert context_service_auth_headers() == {}


def test_headers_present_when_key_set(monkeypatch):
    monkeypatch.setenv("CONTEXT_SERVICE_API_KEY", "ctx-key")
    assert context_service_auth_headers() == {"X-Api-Key": "ctx-key"}
