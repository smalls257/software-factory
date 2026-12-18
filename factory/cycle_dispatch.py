"""Runs one step of a claimed cycle: a nested loop, or a single action or agent."""

from __future__ import annotations

from typing import Awaitable, Callable

from factory.composition.closure_graph import KIND_LOOP
from factory.composition.node_config import node_config_from_closure, with_cycle_number
from factory.cycle_checkpoint import CycleSession
from factory.cycle_nested import run_nested_loop_node
from factory.cycle_pause import take_pause_answer
from factory.node_executor import NodeRunResult
from factory.runtime_artifacts import merge_bound_params

NodeRunner = Callable[..., Awaitable[NodeRunResult]]



async def execute_closure_node(session: CycleSession, node: dict, node_runner: NodeRunner) -> NodeRunResult:
    if node.get("kind") == KIND_LOOP:
        return await run_nested_loop_node(
            session.state, node, run_id=session.inp.RunId,
            execution_trust=session.inp.ExecutionTrust, node_runner=node_runner, answer=take_pause_answer(session),
            cycle_number=session.inp.CycleNumber,
        )
    return await node_runner(
        session.state.model_dump(), run_id=session.inp.RunId,
        node_config=with_cycle_number(
            merge_bound_params(node_config_from_closure(node), session.inp.BoundParams), session.inp.CycleNumber,
        ),
        execution_trust=session.inp.ExecutionTrust,
    )
