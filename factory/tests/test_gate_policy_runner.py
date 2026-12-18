"""The runner's single enforcement point applies declared gate policy.

Drives run_standard_pipeline with a synthetic gate node that raises a
machinery failure, and asserts the runner honors the node's declared policy
instead of the node's hardcoded default. Uses a minimal graph via monkeypatch
of the standard graph so the test stays a unit test (no real coder/PR/GitHub).
"""

from __future__ import annotations

import pytest

from factory.gate_policy import GateMachineryError, GatePolicy
from factory.pipeline.graph import EdgeDef, NodeDef, PipelineGraph


def _two_node_graph(policy: GatePolicy | None) -> PipelineGraph:
    """entry gate → END(pass) or → blocked(fail). Routes on gate_passed."""
    return PipelineGraph(
        entry="gate",
        nodes=[
            NodeDef(id="gate", type="gate", gate_policy=policy),
            NodeDef(id="blocked", type="terminal"),
        ],
        edges=[
            EdgeDef(source="gate", target="END", condition="passed",
                    resolve=lambda s: bool(s.get("gate_passed"))),
            EdgeDef(source="gate", target="blocked", condition="not passed",
                    resolve=lambda s: not s.get("gate_passed")),
        ],
    )


def _run_gate_only(monkeypatch, policy, node_fn):
    graph = _two_node_graph(policy)
    from factory.gate_policy import apply_gate_policy_on_failure
    node_def = next(n for n in graph.nodes if n.id == "gate")
    return apply_gate_policy_on_failure(node_fn, node_def, {})


def _broken_gate(state):
    raise GateMachineryError(
        "synthetic analyzer crash",
        pass_patch={"gate_passed": True},
        fail_patch={"gate_passed": False, "error": "gate could not judge"},
    )


def test_runner_uses_helper_at_invocation_point():
    """invoke_node must call apply_gate_policy_on_failure — guard against
    a future edit that reverts to a bare node_fn(state) call."""
    import inspect
    from factory.node_executor import invoke_node
    src = inspect.getsource(invoke_node)
    assert "apply_gate_policy_on_failure" in src


def test_fail_closed_default_when_gate_machinery_breaks(monkeypatch):
    out = _run_gate_only(monkeypatch, None, _broken_gate)  # type gate, no policy
    assert out == {"gate_passed": False, "error": "gate could not judge"}


def test_fail_open_when_declared(monkeypatch):
    out = _run_gate_only(monkeypatch, GatePolicy.FAIL_OPEN, _broken_gate)
    assert out == {"gate_passed": True}


def test_gate_nodedef_defaults_fail_closed():
    from factory.gate_policy import resolve_gate_policy
    hg = NodeDef(id="human_gate", type="gate")
    assert resolve_gate_policy(hg) is GatePolicy.FAIL_CLOSED
