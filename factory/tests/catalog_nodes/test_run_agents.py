"""Unit tests for run_agents catalog node."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import patch

from factory.catalog_nodes.run_agents import (
    CATALOG_NODE,
    NODE_IMPL,
)
from factory.state import FactoryState


def _state(params: dict) -> FactoryState:
    s = FactoryState(task="dispatch", repo="o/r")
    s.lifecycle_context = {
        "params": params,
        "secrets": {},
        "orchestrator_url": "http://localhost:5085",
    }
    return s


_FAKE_AGENT_OUTPUT = json.dumps({
    "response": "Found 2 issues",
    "critical_count": 0,
    "agent_done": True,
})


class TestDescriptor:
    def test_name(self):
        assert CATALOG_NODE.name == "run_agents"

    def test_declared_writes(self):
        assert "agent_output" in CATALOG_NODE.declared_writes


class TestSingleAgentDispatch:
    def test_missing_role_sets_error(self):
        out = asyncio.run(NODE_IMPL.run(_state({"project_id": "abc"})))
        assert out.error is not None
        assert "role" in out.error

    def test_missing_project_id_sets_error(self):
        out = asyncio.run(NODE_IMPL.run(_state({"role": "qa-functional"})))
        assert out.error is not None
        assert "project_id" in out.error

    def test_happy_path_returns_agent_output(self):
        with patch(
            "factory.catalog_nodes.run_agents.invoke_agent",
            return_value=json.loads(_FAKE_AGENT_OUTPUT),
        ):
            out = asyncio.run(NODE_IMPL.run(_state({
                "role": "qa-functional",
                "project_id": "abc-123",
            })))
        assert out.error is None
        ctx = out.lifecycle_context or {}
        assert ctx["agent_output"]["critical_count"] == 0

    def test_agent_failure_sets_error(self):
        with patch(
            "factory.catalog_nodes.run_agents.invoke_agent",
            side_effect=TimeoutError("agent timed out"),
        ):
            out = asyncio.run(NODE_IMPL.run(_state({
                "role": "qa-functional",
                "project_id": "abc-123",
            })))
        assert out.error is not None
        assert "timed out" in out.error
        assert out.error_category is None

    def test_empty_agent_output_is_categorized_unknown_not_a_silent_success(self):
        """Tracker #76's headline incident: PI produces turns=1, tokens=0, no
        structured response. This path (agent_runner.py, not pi.py) has no
        turns/tokens/provider_errors evidence, so it must report unknown
        honestly instead of manufacturing a fake success payload."""
        from factory.agents.agent_runner import AgentProducedNoOutput

        with patch(
            "factory.catalog_nodes.run_agents.invoke_agent",
            side_effect=AgentProducedNoOutput("PI produced no assistant text"),
        ):
            out = asyncio.run(NODE_IMPL.run(_state({
                "role": "qa-functional",
                "project_id": "abc-123",
            })))
        assert out.error is not None
        assert out.error_category == "unknown"
        # Never a fabricated success — the pre-#76 defect this test guards against.
        ctx = out.lifecycle_context or {}
        assert "agent_output" not in ctx


class TestMultiAgentDispatch:
    def test_parallel_group_merges_results(self):
        call_count = 0
        def fake_invoke(**kwargs):
            nonlocal call_count
            call_count += 1
            return {"response": f"agent-{call_count}", "critical_count": 0}

        with patch(
            "factory.catalog_nodes.run_agents.invoke_agent",
            side_effect=fake_invoke,
        ):
            out = asyncio.run(NODE_IMPL.run(_state({
                "project_id": "abc",
                "agents": [
                    {"role": "qa-functional", "parallel": True},
                    {"role": "qa-exploratory", "parallel": True},
                ],
            })))
        assert out.error is None
        ctx = out.lifecycle_context or {}
        assert len(ctx["agent_output"]["results"]) == 2
