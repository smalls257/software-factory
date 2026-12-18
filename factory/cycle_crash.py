"""Saves the unfinished work of a run that crashed, before its sandbox is removed."""

from __future__ import annotations

import logging
from typing import Awaitable, Callable

from factory.composition.closure_graph import KIND_LOOP
from factory.composition.node_config import node_config_from_closure, with_cycle_number
from factory.cycle_checkpoint import CycleSession
from factory.node_executor import NodeRunResult
from factory.runtime_artifacts import merge_bound_params

logger = logging.getLogger(__name__)

# A crash skips the loop's routing, so the step the loop routes failures to never gets its turn.
SAVES_FAILED_WORK = "publish_failed_work"

# What a step can raise that ends the run as failed.
STEP_CRASHES = (RuntimeError, ValueError, OSError, LookupError, TypeError)


async def save_work_after_crash(
    session: CycleSession, crash: str, node_runner: Callable[..., Awaitable[NodeRunResult]],
) -> str:
    """Run the loop's own failed-work step. Returns the run's error, including why saving failed."""
    node = _failed_work_step(session.inp.Closure)
    if node is None or not _has_unsaved_work(session, node):
        return crash
    state = {**session.state.model_dump(), "error": crash}
    config = with_cycle_number(
        merge_bound_params(node_config_from_closure(node), session.inp.BoundParams), session.inp.CycleNumber,
    )
    try:
        result = await node_runner(
            state, run_id=session.inp.RunId, node_config=config, execution_trust=session.inp.ExecutionTrust,
        )
    except STEP_CRASHES as exc:
        # The crash is what the person must see; a second failure may only add to it.
        logger.exception("Could not save the work of a crashed run", extra={"run_id": session.inp.RunId})
        return f"{crash}\nunfinished work was not saved: {type(exc).__name__}: {exc}"
    return result.patch.get("error") or crash


def _has_unsaved_work(session: CycleSession, node: dict) -> bool:
    already_tried = session.node_counts.get(node["id"], 0) > 0
    return bool(session.state.get("workspace")) and not session.state.get("pr_merged") and not already_tried


def _failed_work_step(closure: dict) -> dict | None:
    """The step can sit in a child loop, which shares the parent's workspace and branch."""
    for node in closure.get("nodes", []):
        if node.get("name") == SAVES_FAILED_WORK:
            return node
        if node.get("kind") == KIND_LOOP and (found := _failed_work_step(node.get("closure") or {})):
            return found
    return None
