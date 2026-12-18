"""The interpreter's routing and kind decisions, tested without Temporal.

Violation prevented: Black Box. If these decisions lived inside the workflow,
the only way to observe a wrong kind dispatch or a wrong edge would be a live
run's outcome."""
import pytest

from factory.composition.closure_graph import (
    GateKindNotInterpretableError,
    KIND_ACTION,
    KIND_AGENT,
    KIND_LOOP,
    NoInterpretedWriterError,
    build_graph_from_closure,
    resolve_kind,
    suspends,
)

TRACER_CLOSURE = {
    "entry_node": "coder",
    "nodes": [
        {"id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {}},
        {"id": "commit", "kind": "action", "name": "commit", "version": 1, "config": {}},
        {"id": "pr", "kind": "action", "name": "pr", "version": 59, "config": {}},
    ],
    "edges": [
        {"source": "coder", "target": "commit", "condition": {"field": "error", "op": "is_null"}},
        {"source": "commit", "target": "pr", "condition": {"field": "error", "op": "is_null"}},
        {"source": "pr", "target": "END", "condition": {"field": "error", "op": "is_null"}},
    ],
}


def test_builds_a_graph_that_routes_the_happy_path():
    graph = build_graph_from_closure(TRACER_CLOSURE)
    assert graph.entry == "coder"
    assert graph.resolve_next("coder", {"error": None}) == "commit"
    assert graph.resolve_next("pr", {"error": None}) == "END"


def test_a_failed_node_does_not_flow_onward():
    """Slice 3's third discovery: every edge gates on the source node's outcome,
    including the terminal edge to END. With no on_error route, a failed node
    matches no edge and the walk halts loudly rather than completing on a lie
    (loop.dag docstring, sdk/src/factory_sdk/dsl/loop.py)."""
    graph = build_graph_from_closure(TRACER_CLOSURE)
    with pytest.raises(RuntimeError, match="No outbound edge resolved"):
        graph.resolve_next("coder", {"error": "boom"})


def test_kinds_resolve_to_interpretable_arms():
    assert resolve_kind({"kind": "agent"}) == KIND_AGENT
    assert resolve_kind({"kind": "action"}) == KIND_ACTION
    assert resolve_kind({"kind": "loop"}) == KIND_LOOP


def test_legacy_gate_kind_is_refused_not_read_as_action():
    """A gate-kind node has no writer for config.suspends anywhere (not
    context-service, not the SDK, not a migration), so reading it as an
    ordinary action would run it past human approval with no signal that
    happened. Migration is slice 7's (design §2); until then this must
    raise, not warn-and-continue."""
    with pytest.raises(GateKindNotInterpretableError, match="human_gate"):
        resolve_kind({"kind": "gate", "id": "human_gate"})


def test_an_unknown_kind_raises_naming_it():
    with pytest.raises(ValueError, match="unknown node kind 'skill'"):
        resolve_kind({"kind": "skill", "id": "summarize"})


def test_a_node_declaring_suspension_is_recognised():
    assert suspends({"config": {"suspends": True}}) is True
    assert suspends({"config": {}}) is False


def test_missing_entry_node_raises_rather_than_defaulting():
    with pytest.raises(KeyError, match="entry_node"):
        build_graph_from_closure({"nodes": [], "edges": []})


def test_the_tracer_closure_still_builds_fine():
    """No edge in TRACER_CLOSURE routes on attempt/feedback_iteration -- the
    refusal below must not fire on ordinary closures."""
    graph = build_graph_from_closure(TRACER_CLOSURE)
    assert graph.entry == "coder"


def test_an_edge_conditioned_on_attempt_is_refused_naming_the_edge_and_field():
    """The live catalog's own coder-retry edge
    (context-service/migrations/023_fix_edge_conditions.sql: `error
    is_not_null AND attempt <= 3`) has no writer on the interpreted path --
    see NoInterpretedWriterError's docstring for the wedged-run consequence
    this refusal exists to prevent."""
    closure = {
        "entry_node": "coder",
        "nodes": [
            {"id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {}},
            {"id": "escalate", "kind": "action", "name": "escalate", "version": 1, "config": {}},
        ],
        "edges": [
            {"source": "coder", "target": "escalate",
             "condition": {"field": "attempt", "op": "gt", "value": 3}},
            {"source": "escalate", "target": "END", "condition": {"always": True}},
        ],
    }
    with pytest.raises(NoInterpretedWriterError, match=r"coder.*escalate.*attempt"):
        build_graph_from_closure(closure)


def test_an_edge_conditioned_on_feedback_iteration_is_refused():
    closure = {
        "entry_node": "human_gate",
        "nodes": [
            {"id": "human_gate", "kind": "action", "name": "human_gate", "version": 1, "config": {}},
            {"id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {}},
        ],
        "edges": [
            {"source": "human_gate", "target": "coder",
             "condition": {"field": "feedback_iteration", "op": "lte", "value": 5}},
            {"source": "coder", "target": "END", "condition": {"always": True}},
        ],
    }
    with pytest.raises(NoInterpretedWriterError, match=r"human_gate.*coder.*feedback_iteration"):
        build_graph_from_closure(closure)


def test_a_closure_carrying_a_gate_node_is_refused_at_build():
    """Finding 1: suspends() reads config.suspends, which nothing produces --
    so an interpreted run of a gate-bearing pin would execute the gate as a
    plain action and silently skip human approval. Refuse it before the
    workflow ever walks the graph, mirroring Fork 6's NoInterpretedWriterError
    refusal for the same reason: there is no correct interpreted-path
    fallback for a gate node today."""
    closure = {
        "entry_node": "human_gate",
        "nodes": [
            {"id": "human_gate", "kind": "gate", "name": "human_gate", "version": 1, "config": {}},
            {"id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {}},
        ],
        "edges": [
            {"source": "human_gate", "target": "coder", "condition": {"always": True}},
            {"source": "coder", "target": "END", "condition": {"always": True}},
        ],
    }
    with pytest.raises(GateKindNotInterpretableError, match="human_gate"):
        build_graph_from_closure(closure)


def test_an_attempt_reference_nested_two_combinators_deep_is_still_refused():
    """Mirrors Task 4b's other_field tree walk: and/or nest arbitrarily, so
    the check must recurse rather than looking only at a condition's top
    level."""
    closure = {
        "entry_node": "coder",
        "nodes": [
            {"id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {}},
            {"id": "escalate", "kind": "action", "name": "escalate", "version": 1, "config": {}},
        ],
        "edges": [
            {"source": "coder", "target": "escalate", "condition": {
                "and": [
                    {"field": "error", "op": "is_not_null"},
                    {"or": [
                        {"field": "attempt", "op": "lte", "value": 3},
                        {"field": "quality_passed", "op": "eq", "value": False},
                    ]},
                ],
            }},
            {"source": "escalate", "target": "END", "condition": {"always": True}},
        ],
    }
    with pytest.raises(NoInterpretedWriterError, match="attempt"):
        build_graph_from_closure(closure)


def test_build_graph_accepts_a_nested_loop_node():
    closure = {
        "entry_node": "coder",
        "nodes": [
            {"id": "coder", "kind": "agent", "config": {}},
            {"id": "inner", "kind": "loop", "config": {}, "closure": {}},
        ],
        "edges": [{"source": "coder", "target": "inner"}],
    }

    graph = build_graph_from_closure(closure)
    assert graph.entry == "coder"
    assert resolve_kind({"id": "inner", "kind": "loop"}) == KIND_LOOP
