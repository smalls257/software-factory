from __future__ import annotations
import asyncio
import httpx
import respx
from httpx import Response

from factory.catalog_nodes.open_issue import CATALOG_NODE, NODE_IMPL
from factory.state import FactoryState


_ORCH = "http://localhost:5085"


def _state(params: dict, *, orchestrator_url: str = _ORCH) -> FactoryState:
    s = FactoryState(task="bug", repo="o/r")
    s.lifecycle_context = {
        "params": params,
        "orchestrator_url": orchestrator_url,
        "error": "deploy fell over",
    }
    return s


def test_descriptor_declares_issue_url():
    assert "issue_url" in CATALOG_NODE.declared_writes


@respx.mock
def test_happy_path_creates_issue_and_writes_url():
    respx.post(f"{_ORCH}/api/github/o/r/issues").mock(
        return_value=Response(200, json={"number": 42, "url": "https://github.com/o/r/issues/42"}))
    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r", "title": "Lifecycle failed"})))
    assert out.error is None  # node clears error after filing the bug
    assert out.lifecycle_context["issue_url"] == "https://github.com/o/r/issues/42"


def test_missing_param_fails_fast():
    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r"})))
    assert "title" in (out.error or "")


@respx.mock
def test_4xx_from_orchestrator_propagates_error():
    respx.post(f"{_ORCH}/api/github/o/r/issues").mock(
        return_value=Response(503, json={"error": "App not configured"}))
    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r", "title": "x"})))
    assert "503" in (out.error or "")
    assert "issue_url" not in (out.lifecycle_context or {})


@respx.mock
def test_transport_error_sets_state_error_and_does_not_write_issue_url():
    respx.post(f"{_ORCH}/api/github/o/r/issues").mock(
        side_effect=httpx.ConnectError("boom"))

    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r", "title": "x"})))
    assert "ConnectError" in (out.error or "")
    assert "issue_url" not in (out.lifecycle_context or {})


@respx.mock
def test_orchestrator_url_env_var_overrides_default_host(monkeypatch):
    # E2E + air-gapped CI need to point open_issue at a stub orchestrator. Without
    # env override the node would always hit http://localhost:5085.
    monkeypatch.setenv("ORCHESTRATOR_URL", "http://stub.test:9000")
    respx.post("http://stub.test:9000/api/github/o/r/issues").mock(
        return_value=Response(200, json={"number": 1, "url": "http://stub.test:9000/o/r/issues/1"}))

    # No orchestrator_url in ctx → env var consulted
    s = FactoryState(task="bug", repo="o/r")
    s.lifecycle_context = {"params": {"repo": "o/r", "title": "x"}, "error": "x"}

    out = asyncio.run(NODE_IMPL.run(s))
    assert out.error is None
    assert out.lifecycle_context["issue_url"] == "http://stub.test:9000/o/r/issues/1"


@respx.mock
def test_non_json_body_sets_state_error_and_does_not_write_issue_url():
    # A 502 from an upstream proxy may return HTML — orchestrator error path
    # still surfaces as state.error via the HTTPStatusError branch.
    respx.post(f"{_ORCH}/api/github/o/r/issues").mock(
        return_value=Response(502, content=b"<html>bad gateway</html>"))

    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r", "title": "x"})))
    assert "502" in (out.error or ""), (
        "user-visible error must name the HTTP status, not a Python exception class"
    )
    assert "issue_url" not in (out.lifecycle_context or {})
