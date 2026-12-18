"""Isolated execution engine for nested `kind: "loop"` closure nodes.

Violation prevented: Distributed Monolith & Silent Fallback at loop boundaries.
A child loop runs in a fresh FactoryState carrying only shared workspace and
provider context, never mutating parent scratch fields. Only declared outputs
(plus `error` on failure) flow back to the parent. A suspending gate inside a
child returns a pause record, which the caller saves and later hands back with
the person's answer.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Awaitable, Callable

from factory.composition.closure_graph import KIND_LOOP, build_graph_from_closure, suspends
from factory.composition.node_config import node_config_from_closure, with_cycle_number
from factory.cycle_child_state import isolated_child_state, project_parent_patch
from factory.cycle_checkpoint import gate_decision_patch
from factory.cycle_pause import PauseAnswer, record_pause, restore_state
from factory.cycle_repeat import has_converged, max_cycles_of
from factory.node_executor import NodeRunResult, run_cycle_node
from factory.pipeline.graph import PipelineGraph
from factory.pipeline.step_policy import MAX_PIPELINE_STEPS, _apply_patch
from factory.state import FactoryState

logger = logging.getLogger(__name__)
MAX_NESTING_DEPTH = 10
NodeRunner = Callable[..., Awaitable[NodeRunResult]]

@dataclass(frozen=True)
class _ChildWalkContext:
    parent_node_id: str
    run_id: str
    execution_trust: str
    node_runner: NodeRunner
    depth: int
    graph: PipelineGraph
    nodes_by_id: dict[str, dict]
    entry_node: str
    cycle_number: int | None = None


@dataclass(frozen=True)
class _ChildWalk:
    state: FactoryState
    outputs: list[str]
    pause: dict | None = None


def _resolve_next_child(graph: PipelineGraph, child_id: str, state: FactoryState) -> tuple[str | None, bool]:
    try:
        nxt = graph.resolve_next(child_id, state.model_dump())
    except RuntimeError:
        return None, True
    return (None if nxt == "END" else nxt), False


async def _execute_child_node(
    child_state: FactoryState, child_node: dict, ctx: _ChildWalkContext, answer: PauseAnswer | None,
) -> NodeRunResult:
    if child_node.get("kind") == KIND_LOOP:
        return await run_nested_loop_node(
            child_state, child_node, run_id=ctx.run_id,
            execution_trust=ctx.execution_trust, node_runner=ctx.node_runner, depth=ctx.depth + 1, cycle_number=ctx.cycle_number,
            answer=answer.for_inner_loop() if answer else None,
        )
    return await ctx.node_runner(
        child_state.model_dump(), run_id=ctx.run_id,
        node_config=with_cycle_number(node_config_from_closure(child_node), ctx.cycle_number),
        execution_trust=ctx.execution_trust,
    )


async def _run_or_pause(
    child_state: FactoryState, child_node: dict, ctx: _ChildWalkContext, answer: PauseAnswer | None,
) -> NodeRunResult:
    if suspends(child_node):
        if answer is None or answer.decision is None:
            return NodeRunResult(patch={}, pause=record_pause(child_state, at=child_node["id"]))
        return NodeRunResult(patch=gate_decision_patch(answer.decision))
    result = await _execute_child_node(child_state, child_node, ctx, answer)
    if result.pause is None:
        return result
    return replace(result, pause=record_pause(child_state, at=child_node["id"], inner=result.pause))


async def _walk_child_once(
    child_state: FactoryState, ctx: _ChildWalkContext, answer: PauseAnswer | None = None,
) -> _ChildWalk:
    current: str | None = answer.pause["at"] if answer else ctx.entry_node
    outputs: list[str] = []
    steps = 0
    while current:
        steps += 1
        if steps > MAX_PIPELINE_STEPS:
            raise RuntimeError(f"Nested loop '{ctx.parent_node_id}' exceeded {MAX_PIPELINE_STEPS} steps")
        child_node = ctx.nodes_by_id[current]
        result = await _run_or_pause(child_state, child_node, ctx, answer)
        answer = None  # it answers one gate; a later one asks again
        if result.agent_output:
            outputs.append(result.agent_output)
        if result.pause:
            return _ChildWalk(child_state, outputs, result.pause)
        child_state = _apply_patch(child_state, result.patch)
        nxt, unrouted = _resolve_next_child(ctx.graph, current, child_state)
        if unrouted and child_state.error is None:
            msg = f"Nested loop '{ctx.parent_node_id}' halted at '{current}': no outbound edge resolved"
            child_state = child_state.model_copy(update={"error": msg})
        current = nxt
    return _ChildWalk(child_state, outputs)


def _context_of(
    node: dict, *, run_id: str, execution_trust: str, node_runner: NodeRunner, depth: int,
    cycle_number: int | None = None,
) -> _ChildWalkContext:
    node_id = node.get("id") or node.get("name") or "<unnamed>"
    if depth >= MAX_NESTING_DEPTH:
        raise RuntimeError(f"Nested loop '{node_id}' exceeded max nesting depth {MAX_NESTING_DEPTH}")
    closure = node.get("closure")
    if not isinstance(closure, dict):
        raise ValueError(f"Nested loop node {node_id!r} is missing a closure dict")
    return _ChildWalkContext(
        parent_node_id=node_id, run_id=run_id, execution_trust=execution_trust,
        node_runner=node_runner, depth=depth, graph=build_graph_from_closure(closure),
        nodes_by_id={n["id"]: n for n in closure.get("nodes", [])}, entry_node=closure["entry_node"],
        cycle_number=cycle_number,
    )


async def _repeat_child(
    child_state: FactoryState, ctx: _ChildWalkContext, repeat_config: dict | None, answer: PauseAnswer | None,
) -> tuple[_ChildWalk, dict]:
    """Walk the child until it converges, fails, pauses or uses up its cycles."""
    first, history = (answer.pause["cycle"], list(answer.pause["history"])) if answer else (0, [])
    convergence = repeat_config.get("convergence") if isinstance(repeat_config, dict) else None
    outputs: list[str] = []
    converged = False
    for cycle in range(first, max_cycles_of(repeat_config)):
        walk = await _walk_child_once(child_state, ctx, answer)
        outputs.extend(walk.outputs)
        if walk.pause:
            walk = replace(walk, pause={**walk.pause, "cycle": cycle, "history": history})
            break
        converged = walk.state.error is None and has_converged(convergence, walk.state, history)
        if converged or walk.state.error is not None:
            break
        answer, child_state = None, walk.state
    return replace(walk, outputs=outputs), {"cycles_run": cycle + 1, "converged": converged}


async def run_nested_loop_node(
    parent_state: FactoryState | dict,
    node: dict,
    *,
    run_id: str,
    execution_trust: str = "trusted",
    node_runner: NodeRunner = run_cycle_node,
    depth: int = 0,
    answer: PauseAnswer | None = None,
    cycle_number: int | None = None,
) -> NodeRunResult:
    """Execute a `kind: 'loop'` node in isolated child state; `answer` continues it from a saved pause."""
    ctx = _context_of(node, run_id=run_id, execution_trust=execution_trust, node_runner=node_runner, depth=depth,
                       cycle_number=cycle_number)
    child_state = isolated_child_state(parent_state)
    if answer:
        child_state = restore_state(child_state, answer.pause)
    logger.info("Nested loop started", extra={"run_id": run_id, "node_id": ctx.parent_node_id})
    walk, progress = await _repeat_child(child_state, ctx, node["closure"].get("repeat_config"), answer)
    logger.info(
        "Nested loop %s", "paused" if walk.pause else "finished",
        extra={"run_id": run_id, "node_id": ctx.parent_node_id, **progress},
    )
    agent_output = "\n".join(walk.outputs) or None
    if walk.pause:
        return NodeRunResult(patch={}, agent_output=agent_output, pause=walk.pause)
    patch = project_parent_patch(walk.state, list(node["closure"].get("outputs") or []))
    return NodeRunResult(patch=patch, agent_output=agent_output, metadata=progress)
