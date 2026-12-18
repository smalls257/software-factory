"""A gate whose machinery cannot judge must follow its declared policy."""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from factory.gate_policy import GateMachineryError, GatePolicy
from factory.node_executor import invoke_node, node_def_for_declared_policy
from factory.state import FactoryState


def _state():
    return FactoryState(task="t", repo="r", branch="b")


def _machinery_failure():
    return GateMachineryError(
        "evaluator unreachable",
        pass_patch={"gate_passed": True},
        fail_patch={"gate_passed": False},
    )


def test_fail_closed_gate_applies_the_fail_patch():
    def failing_gate(state):
        raise _machinery_failure()

    node_def = SimpleNamespace(id="quality_gate", gate_policy=GatePolicy.FAIL_CLOSED)
    assert invoke_node(failing_gate, _state(), node_def=node_def) == {"gate_passed": False}


def test_fail_open_gate_applies_the_pass_patch():
    def failing_gate(state):
        raise _machinery_failure()

    node_def = SimpleNamespace(id="advisory_check", gate_policy=GatePolicy.FAIL_OPEN)
    assert invoke_node(failing_gate, _state(), node_def=node_def) == {"gate_passed": True}


def test_non_gate_exception_still_propagates():
    def broken_node(state):
        raise ValueError("real bug")

    node_def = SimpleNamespace(id="coder", gate_policy=None)
    with pytest.raises(ValueError, match="real bug"):
        invoke_node(broken_node, _state(), node_def=node_def)


def test_no_node_def_preserves_current_behavior():
    assert invoke_node(lambda state: {"done": True}, _state()) == {"done": True}


def test_declared_fail_open_reaches_invoke_node():
    def failing_gate(state):
        raise _machinery_failure()

    node_def = node_def_for_declared_policy("advisory_check", {"gate_policy": "fail_open"})
    assert invoke_node(failing_gate, _state(), node_def=node_def) == {"gate_passed": True}


def test_declared_route_to_human_reaches_invoke_node():
    def failing_gate(state):
        raise GateMachineryError(
            "evaluator unreachable",
            pass_patch={"gate_passed": True},
            fail_patch={"gate_passed": False},
            human_patch={"routed": True},
        )

    node_def = node_def_for_declared_policy("human_gate", {"gate_policy": "route_to_human"})
    assert invoke_node(failing_gate, _state(), node_def=node_def) == {"routed": True}


def test_null_and_absent_gate_policy_fail_closed():
    def failing_gate(state):
        raise _machinery_failure()

    for cfg in ({"gate_policy": None}, {}, None):
        node_def = node_def_for_declared_policy("", cfg)
        assert invoke_node(failing_gate, _state(), node_def=node_def) == {"gate_passed": False}


def test_invalid_declared_policy_string_raises():
    with pytest.raises(ValidationError):
        node_def_for_declared_policy("quality_gate", {"gate_policy": "maybe"})
