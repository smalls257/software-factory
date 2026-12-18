from __future__ import annotations

import asyncio
import socket

import httpx
import pytest
import respx
from httpx import Response

from factory.catalog_nodes import check_health_url
from factory.catalog_nodes.check_health_url import (
    ACTION, CATALOG_NODE, NODE_IMPL, REQUIRED_SECRETS,
)
from factory.state import FactoryState

_URL = "https://example.test/health"


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """example.test resolves to a public address, so the probe check needs no network.

    Pinning is left off here because respx mocks by hostname; test_probe_target covers the pinned transport.
    """
    answer = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: answer)
    monkeypatch.setattr(check_health_url, "_transport_for", lambda url, verdict: None)


def _state(params: dict) -> FactoryState:
    s = FactoryState(task="probe", repo="o/r")
    s.lifecycle_context = {"params": params}
    return s


def _run(params: dict) -> FactoryState:
    return asyncio.run(NODE_IMPL.run(_state(params)))


def test_descriptor_declares_check_writes_and_no_secrets():
    assert CATALOG_NODE.name == "check_health_url"
    assert {"healthy", "latency_ms", "check_outcome", "check_report", "gate_passed", "error"} <= set(
        CATALOG_NODE.declared_writes
    )
    assert REQUIRED_SECRETS == []
    assert ACTION.tags == ("monitor",)


@respx.mock
def test_200_passes_and_records_latency():
    respx.get(_URL).mock(return_value=Response(200, text="ok"))
    out = _run({"url": _URL})
    assert out.check_outcome == "passed"
    assert out.gate_passed is True
    assert out.error is None
    assert out.lifecycle_context["healthy"] is True
    assert out.lifecycle_context["latency_ms"] >= 0


@respx.mock
def test_503_fails_and_names_the_status():
    respx.get(_URL).mock(return_value=Response(503, text="down"))
    out = _run({"url": _URL})
    assert out.check_outcome == "failed"
    assert out.gate_passed is False
    assert "503" in (out.error or "")
    assert out.lifecycle_context["healthy"] is False


@respx.mock
def test_connection_refused_fails_because_the_service_is_down():
    respx.get(_URL).mock(side_effect=httpx.ConnectError("refused"))
    out = _run({"url": _URL})
    assert out.check_outcome == "failed"
    assert "refused" in (out.error or "")
    assert out.error_category == "infra"


@respx.mock
def test_timeout_fails():
    respx.get(_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    assert _run({"url": _URL}).check_outcome == "failed"


@pytest.mark.parametrize("params", [{}, {"url": ""}, {"url": "  "}, {"url": "${prod_health_url}"}])
def test_unusable_url_could_not_run(params):
    out = _run(params)
    assert out.check_outcome == "could_not_run"
    assert out.gate_passed is False
    assert (out.error or "").startswith("COULD_NOT_RUN check_health_url:")
    assert out.lifecycle_context["healthy"] is False


@respx.mock
def test_metadata_address_is_refused_without_a_request(monkeypatch):
    monkeypatch.setenv("FACTORY_PROBE_ALLOWED_HOSTS", "169.254.169.254")
    route = respx.get("http://169.254.169.254/latest/meta-data").mock(return_value=Response(200))
    out = _run({"url": "http://169.254.169.254/latest/meta-data"})
    assert out.check_outcome == "could_not_run"
    assert "never probed" in out.check_report["reason"]
    assert not route.called


@respx.mock
def test_loopback_is_refused_unless_the_operator_allows_the_host(monkeypatch):
    monkeypatch.delenv("FACTORY_PROBE_ALLOWED_HOSTS", raising=False)
    route = respx.get("http://127.0.0.1:18080/health").mock(return_value=Response(200))
    assert _run({"url": "http://127.0.0.1:18080/health"}).check_outcome == "could_not_run"
    assert not route.called
    monkeypatch.setenv("FACTORY_PROBE_ALLOWED_HOSTS", "127.0.0.1")
    assert _run({"url": "http://127.0.0.1:18080/health"}).check_outcome == "passed"
