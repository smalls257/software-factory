"""Tests for the gate-policy composition seam (PH4, finding #9)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from factory.gate_policy import (
    GateMachineryError,
    GatePolicy,
    apply_gate_policy_on_failure,
    resolve_gate_policy,
    select_gate_outcome,
)


@dataclass
class _FakeNodeDef:
    """Stub shaped like factory.pipeline.graph.NodeDef."""
    id: str = "sample_gate"
    type: str = "work"
    gate_policy: GatePolicy | None = None


def _machinery_error() -> GateMachineryError:
    return GateMachineryError(
        "analyzer crashed",
        pass_patch={"gate_passed": True},
        fail_patch={"gate_passed": False, "pr_classification": "needs_human_review"},
        human_patch={"pr_classification": "needs_human_review"},
    )


# ── resolve_gate_policy: the default rule ─────────────────────────────────────

def test_explicit_policy_wins():
    node = _FakeNodeDef(type="gate", gate_policy=GatePolicy.FAIL_OPEN)
    assert resolve_gate_policy(node) is GatePolicy.FAIL_OPEN


def test_safety_gate_with_no_policy_defaults_fail_closed():
    node = _FakeNodeDef(type="gate", gate_policy=None)
    assert resolve_gate_policy(node) is GatePolicy.FAIL_CLOSED


def test_non_gate_with_no_policy_defaults_fail_open():
    node = _FakeNodeDef(type="work", gate_policy=None)
    assert resolve_gate_policy(node) is GatePolicy.FAIL_OPEN


def test_string_policy_is_coerced():
    node = _FakeNodeDef(gate_policy="route_to_human")
    assert resolve_gate_policy(node) is GatePolicy.ROUTE_TO_HUMAN


def test_plain_dict_is_rejected_not_silently_fail_open():
    """A dict has no readable gate_policy/type — getattr(dict, ...) returns
    None for both, which used to resolve FAIL_OPEN. That would let a broken
    quality/reviewer gate silently PASS a run instead of blocking it. Reject
    the shape loudly instead of guessing a posture for it."""
    with pytest.raises(TypeError, match=r"dict"):
        resolve_gate_policy({"gate_policy": None, "type": "gate"})


def test_object_with_neither_attribute_is_rejected():
    class _Opaque:
        pass

    with pytest.raises(TypeError, match="NodeDef-like"):
        resolve_gate_policy(_Opaque())


# ── select_gate_outcome: policy → node-supplied patch ─────────────────────────

def test_fail_open_selects_pass_patch():
    out = select_gate_outcome(GatePolicy.FAIL_OPEN, _machinery_error())
    assert out == {"gate_passed": True}


def test_fail_closed_selects_fail_patch():
    out = select_gate_outcome(GatePolicy.FAIL_CLOSED, _machinery_error())
    assert out == {"gate_passed": False, "pr_classification": "needs_human_review"}


def test_route_to_human_selects_human_patch():
    out = select_gate_outcome(GatePolicy.ROUTE_TO_HUMAN, _machinery_error())
    assert out == {"pr_classification": "needs_human_review"}


def test_human_patch_defaults_to_fail_patch_when_absent():
    err = GateMachineryError(
        "boom", pass_patch={"gate_passed": True}, fail_patch={"gate_passed": False},
    )
    assert select_gate_outcome(GatePolicy.ROUTE_TO_HUMAN, err) == {"gate_passed": False}


def test_route_to_human_without_distinct_human_patch_warns(caplog):
    """A route_to_human that degrades to the fail patch must be visible, not silent."""
    err = GateMachineryError(
        "boom", pass_patch={"gate_passed": True}, fail_patch={"gate_passed": False},
    )
    with caplog.at_level("WARNING", logger="factory.gate_policy"):
        select_gate_outcome(GatePolicy.ROUTE_TO_HUMAN, err)
    assert any("route_to_human resolving to the fail patch" in r.message for r in caplog.records)


def test_route_to_human_with_distinct_human_patch_does_not_warn(caplog):
    with caplog.at_level("WARNING", logger="factory.gate_policy"):
        select_gate_outcome(GatePolicy.ROUTE_TO_HUMAN, _machinery_error())
    assert not any("route_to_human resolving to the fail patch" in r.message for r in caplog.records)


# ── apply_gate_policy_on_failure: the single enforcement point ─────────────────

def test_healthy_node_passes_through_untouched():
    node = _FakeNodeDef(type="gate")
    def healthy(state):
        return {"gate_passed": True, "review_summary": "ok"}
    assert apply_gate_policy_on_failure(healthy, node, {}) == {
        "gate_passed": True, "review_summary": "ok",
    }


def test_machinery_failure_on_safety_gate_fails_closed_by_default():
    node = _FakeNodeDef(type="gate", gate_policy=None)
    def broken(state):
        raise _machinery_error()
    out = apply_gate_policy_on_failure(broken, node, {})
    assert out == {"gate_passed": False, "pr_classification": "needs_human_review"}


def test_machinery_failure_with_fail_open_passes():
    node = _FakeNodeDef(type="work", gate_policy=GatePolicy.FAIL_OPEN)
    def broken(state):
        raise _machinery_error()
    assert apply_gate_policy_on_failure(broken, node, {}) == {"gate_passed": True}


def test_machinery_failure_with_route_to_human_routes():
    node = _FakeNodeDef(type="work", gate_policy=GatePolicy.ROUTE_TO_HUMAN)
    def broken(state):
        raise _machinery_error()
    assert apply_gate_policy_on_failure(broken, node, {}) == {
        "pr_classification": "needs_human_review",
    }


def test_non_gate_exceptions_still_propagate():
    node = _FakeNodeDef(type="gate")
    def broken(state):
        raise RuntimeError("real bug — not a gate machinery failure")
    with pytest.raises(RuntimeError):
        apply_gate_policy_on_failure(broken, node, {})
