"""Unit tests for the non-Temporal node executor (factory/node_executor.py)."""

from __future__ import annotations

import asyncio
import socket

import pytest

import factory.node_executor as ne
from factory.gate_policy import GateMachineryError


def test_node_config_with_function_ref_loads_function():
    from factory.function_loader import load_node_function

    fn = load_node_function("json.loads")
    assert callable(fn)
    assert fn.__name__ == "loads"


def test_node_config_with_function_ref_for_known_node():
    from factory.function_loader import load_node_function

    fn = load_node_function("factory.nodes.check_code_quality.check_code_quality_node")
    assert callable(fn)


@pytest.mark.asyncio
async def test_run_cycle_node_raises_when_no_function_ref_and_wrong_type():
    with pytest.raises(ValueError, match="run_cycle_node"):
        await ne.run_cycle_node(
            {"task": "test", "workspace": "/tmp"},
            run_id="run-x",
            node_config={"node_type": "gate"},
        )


@pytest.mark.asyncio
async def test_run_cycle_node_raises_when_config_is_none():
    with pytest.raises(ValueError, match="run_cycle_node"):
        await ne.run_cycle_node(
            {"task": "test", "workspace": "/tmp"},
            run_id="run-y",
            node_config=None,
        )


def test_run_cycle_node_gate_machinery_failure_fails_closed(monkeypatch):
    def broken_gate(state):
        raise GateMachineryError(
            "evaluator unreachable",
            pass_patch={"gate_passed": True},
            fail_patch={"gate_passed": False},
        )

    monkeypatch.setattr(ne, "load_node_function", lambda ref: broken_gate)

    out = asyncio.run(ne.run_cycle_node(
        {"task": "test", "workspace": "/tmp"},
        run_id="run-gate-1",
        node_config={
            "node_name": "quality_gate",
            "node_type": "gate",
            "function_ref": "factory.nodes.check_code_quality.check_code_quality_node",
        },
    ))
    assert out.patch == {"gate_passed": False}


def test_run_cycle_node_surfaces_generic_agent_output(monkeypatch):
    async def fake_generic(state, config, *, run_id=None):
        return {"agent_output": "GENERATED REPORT TEXT"}

    monkeypatch.setattr(ne, "run_generic_agent", fake_generic)

    out = asyncio.run(ne.run_cycle_node(
        {"task": "write a report", "workspace": "/tmp/x"},
        run_id="run-agentout-1",
        node_config={
            "node_name": "analyst",
            "node_type": "agent",
            "system_prompt": "s",
            "task_prompt_template": "t",
        },
    ))
    assert out.agent_output == "GENERATED REPORT TEXT"
    assert "agent_output" not in out.patch


def test_run_cycle_node_injects_config_params_into_lifecycle_context(monkeypatch):
    captured = {}

    def node_fn(state):
        captured["params"] = (state.lifecycle_context or {}).get("params")
        return {}

    monkeypatch.setattr(ne, "load_node_function", lambda ref: node_fn)

    asyncio.run(ne.run_cycle_node(
        {"task": "deploy", "workspace": "/tmp"},
        run_id="run-params-1",
        node_config={
            "node_name": "build",
            "node_type": "action",
            "function_ref": "factory.catalog_nodes.build_docker_image",
            "params": {"registry": "localhost:5500", "image": "app"},
        },
    ))
    assert captured["params"] == {"registry": "localhost:5500", "image": "app"}


def test_run_cycle_node_with_no_config_params_leaves_lifecycle_context_absent(monkeypatch):
    captured = {}

    def node_fn(state):
        captured["ctx"] = state.lifecycle_context
        return {}

    monkeypatch.setattr(ne, "load_node_function", lambda ref: node_fn)

    asyncio.run(ne.run_cycle_node(
        {"task": "deploy", "workspace": "/tmp"},
        run_id="run-params-2",
        node_config={
            "node_name": "build",
            "node_type": "action",
            "function_ref": "factory.catalog_nodes.build_docker_image",
        },
    ))
    assert captured["ctx"] is None


@pytest.fixture
def probe_dns(monkeypatch):
    """`orchestrator` is a compose name: private, so the operator allows it, and a refused lookup would not be probed."""
    monkeypatch.setenv("FACTORY_PROBE_ALLOWED_HOSTS", "orchestrator")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.18.0.5", 0))])


@pytest.mark.usefixtures("probe_dns")
def test_run_cycle_node_awaits_async_catalog_node_impl_run():
    from unittest.mock import AsyncMock

    class _FakeResp:
        status_code = 200

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get.return_value = _FakeResp()

    import factory.catalog_nodes.check_health_url as probe_mod
    original_client = probe_mod.httpx.AsyncClient
    probe_mod.httpx.AsyncClient = lambda **_kw: mock_client
    try:
        out = asyncio.run(ne.run_cycle_node(
            {"task": "observe", "workspace": "/tmp"},
            run_id="run-async-probe",
            node_config={
                "node_name": "check_health_url",
                "node_type": "action",
                "function_ref": "factory.catalog_nodes.check_health_url.NODE_IMPL.run",
                "params": {"url": "http://orchestrator:8080/health"},
            },
        ))
    finally:
        probe_mod.httpx.AsyncClient = original_client

    assert out.patch["error"] is None
    assert out.patch["lifecycle_context"]["healthy"] is True
