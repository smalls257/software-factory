"""Unit tests for isolated nested loop execution and closure_graph loop support."""

from __future__ import annotations

import pytest

from factory.composition.closure_graph import (
    KIND_LOOP,
    GateKindNotInterpretableError,
    NoInterpretedWriterError,
    build_graph_from_closure,
    resolve_kind,
)
from factory.cycle_nested import run_nested_loop_node
from factory.node_executor import NodeRunResult
from factory.state import FactoryState


def _child_closure(*, repeat_config=None, outputs=None, with_gate: bool = False, with_on_error: bool = False) -> dict:
    nodes = [
        {"id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {}},
        {"id": "pr", "kind": "action", "name": "pr", "version": 59, "config": {"function_ref": "x:pr"}},
    ]
    edges = [
        {"source": "coder", "target": "pr", "condition": {"field": "error", "op": "is_null"}},
    ]
    if with_on_error:
        edges.append({"source": "coder", "target": "END", "condition": {"field": "error", "op": "is_not_null"}})
    if with_gate:
        nodes.append({
            "id": "human_gate", "kind": "action", "name": "human_gate", "version": 60,
            "config": {"suspends": True, "function_ref": "x:gate"},
        })
        edges.extend([
            {"source": "pr", "target": "human_gate", "condition": {"field": "error", "op": "is_null"}},
            {"source": "human_gate", "target": "END", "condition": {"field": "error", "op": "is_null"}},
        ])
    else:
        edges.append({"source": "pr", "target": "END", "condition": {"field": "error", "op": "is_null"}})
    closure = {
        "entry_node": "coder",
        "nodes": nodes,
        "edges": edges,
        "outputs": list(outputs or []),
    }
    if repeat_config is not None:
        closure["repeat_config"] = repeat_config
    return closure


def test_closure_graph_allows_loop_kind_while_preserving_gate_and_attempt_refusals():
    assert resolve_kind({"kind": "loop", "id": "sub"}) == KIND_LOOP
    parent = {
        "entry_node": "sub",
        "nodes": [{"id": "sub", "kind": "loop", "name": "sub", "version": 1, "config": {}, "closure": _child_closure()}],
        "edges": [{"source": "sub", "target": "END", "condition": {"field": "error", "op": "is_null"}}],
    }
    graph = build_graph_from_closure(parent)
    assert graph.entry == "sub"

    gate_closure = {
        "entry_node": "g",
        "nodes": [{"id": "g", "kind": "gate", "config": {}}],
        "edges": [{"source": "g", "target": "END", "condition": {"always": True}}],
    }
    with pytest.raises(GateKindNotInterpretableError):
        build_graph_from_closure(gate_closure)

    attempt_closure = {
        "entry_node": "a",
        "nodes": [{"id": "a", "kind": "action", "config": {}}],
        "edges": [{"source": "a", "target": "END", "condition": {"field": "attempt", "op": "lte", "value": 3}}],
    }
    with pytest.raises(NoInterpretedWriterError):
        build_graph_from_closure(attempt_closure)


@pytest.mark.asyncio
async def test_nested_loop_isolates_child_state_and_scopes_declared_outputs():
    parent = FactoryState(
        task="ship feature",
        repo="org/repo",
        workspace="/tmp/ws",
        container_id="cid-1",
        branch="agent/feat",
        provider_env={"PI_MODEL": "local"},
        error="stale parent error",
        last_commit_sha="parent-sha",
        gate_passed=True,
        pr_url="https://parent/pr/1",
    )
    seen_child_states: list[tuple[dict, str]] = []

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        seen_child_states.append((state, execution_trust))
        if node_config["node_name"] == "coder":
            return NodeRunResult(
                patch={"last_commit_sha": "child-sha", "lines_changed": 42},
                agent_output="coded",
            )
        return NodeRunResult(patch={"pr_url": "https://child/pr/2"})

    node = {
        "id": "sub",
        "kind": "loop",
        "name": "sub",
        "version": 1,
        "closure": _child_closure(outputs=["pr_url"]),
    }
    result = await run_nested_loop_node(
        parent, node, run_id="run-1", execution_trust="untrusted", node_runner=fake_runner,
    )

    first_state, first_trust = seen_child_states[0]
    assert first_trust == "untrusted"
    assert first_state["workspace"] == "/tmp/ws"
    assert first_state["container_id"] == "cid-1"
    assert first_state["repo"] == "org/repo"
    assert first_state["branch"] == "agent/feat"
    assert first_state["provider_env"] == {"PI_MODEL": "local"}
    assert first_state["error"] is None
    assert first_state["last_commit_sha"] is None
    assert first_state["gate_passed"] is False
    assert first_state["pr_url"] == "https://parent/pr/1", "later phases act on the same pull request"

    assert result.patch == {"pr_url": "https://child/pr/2", "last_commit_sha": "child-sha"}
    assert "lines_changed" not in result.patch
    assert result.agent_output == "coded"


@pytest.mark.asyncio
async def test_nested_loop_repeats_until_predicate_convergence_and_breaks_early():
    cycles_seen: list[int] = []

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        if node_config["node_name"] == "coder":
            cycles_seen.append(1)
            passed = len(cycles_seen) >= 2
            return NodeRunResult(patch={"quality_passed": passed})
        return NodeRunResult(patch={})

    node = {
        "id": "converge",
        "kind": "loop",
        "closure": _child_closure(
            repeat_config={"max_cycles": 4, "convergence": {"field": "quality_passed", "op": "eq", "value": True}},
            outputs=["quality_passed"],
        ),
    }
    result = await run_nested_loop_node(FactoryState(repo="o/r"), node, run_id="run-2", node_runner=fake_runner)

    assert len(cycles_seen) == 2
    assert result.patch == {"quality_passed": True}
    assert result.metadata == {"cycles_run": 2, "converged": True}


@pytest.mark.asyncio
async def test_nested_loop_repeats_until_metric_convergence():
    values = iter([8, 2, 1, 0])

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        if node_config["node_name"] == "coder":
            return NodeRunResult(patch={"lines_changed": next(values)})
        return NodeRunResult(patch={})

    node = {
        "id": "metric_loop",
        "kind": "loop",
        "closure": _child_closure(
            repeat_config={"max_cycles": 4, "convergence": {"metric": "lines_changed", "threshold": 5.0, "window": 2}},
            outputs=["lines_changed"],
        ),
    }
    result = await run_nested_loop_node(FactoryState(repo="o/r"), node, run_id="run-3", node_runner=fake_runner)

    assert result.metadata == {"cycles_run": 3, "converged": True}
    assert result.patch == {"lines_changed": 1}


@pytest.mark.asyncio
async def test_nested_loop_breaks_early_on_error_and_propagates_error():
    calls = 0

    async def failing_runner(state, *, run_id, node_config, execution_trust):
        nonlocal calls
        calls += 1
        return NodeRunResult(patch={"error": "lint failed", "lines_changed": 99})

    node = {
        "id": "failing",
        "kind": "loop",
        "closure": _child_closure(
            repeat_config={"max_cycles": 3},
            outputs=["pr_url"],
            with_on_error=True,
        ),
    }
    result = await run_nested_loop_node(FactoryState(repo="o/r"), node, run_id="run-4", node_runner=failing_runner)

    assert calls == 1
    assert result.patch == {"error": "lint failed"}


def test_a_nested_loop_is_told_the_run_starts_from_saved_work():
    from factory.cycle_child_state import isolated_child_state

    child = isolated_child_state({"task": "t", "feedback_reason": "Continue the saved work.", "gate_passed": True})

    assert child.feedback_reason == "Continue the saved work."
    assert child.gate_passed is False
