"""HTTPS cycle walker: initializes sandbox, walks Pin closure, checkpoints, and completes."""

from __future__ import annotations

import asyncio, contextlib, logging
from datetime import datetime, timezone
from typing import Awaitable, Callable

from factory.composition.closure_graph import build_graph_from_closure, suspends
from factory.cycle_api_client import CycleApiClient, LeaseError, heartbeat_loop
from factory.cycle_checkpoint import (
    CycleSession,
    build_checkpoint_payload,
    build_complete_payload,
    build_setup_failure_payload,
    build_suspend_payload,
    claim_to_cycle_input,
    gate_decision_patch,
    publish_gate_waiting,
    publish_node_completed,
    publish_node_started,
)
from factory.cycle_crash import STEP_CRASHES, save_work_after_crash
from factory.cycle_dispatch import execute_closure_node
from factory.cycle_pause import innermost, pause_path, restore_state
from factory.cycle_observability import finalize_cycle_observability
from factory.cycle_provider_env import NonRetryableCycleError
from factory.cycle_sandbox_keep import hand_over_kept_sandbox, mark_sandbox_kept, with_kept_sandbox
from factory.node_executor import NodeRunResult, run_cycle_node
from factory.pipeline.step_policy import MAX_PIPELINE_STEPS, _apply_patch
from factory.pipeline_setup import cleanup_cycle_sandbox, initialize_cycle_state
from factory.state import FactoryState

logger = logging.getLogger(__name__)
DEFAULT_HEARTBEAT_INTERVAL_S = 20.0
NodeRunner = Callable[..., Awaitable[NodeRunResult]]


async def _teardown_sandbox(session: CycleSession) -> None:
    if session.sandbox_cleaned:
        return
    session.sandbox_cleaned = True
    await cleanup_cycle_sandbox(
        session.state.get("container_id"),
        session.state.get("workspace"),
        session.inp.RunId,
    )


def _resolve_next_or_none(session: CycleSession, current: str) -> str | None:
    try:
        return session.graph.resolve_next(current, session.state.model_dump())
    except RuntimeError:
        return None


async def _suspend_run(session: CycleSession, node_id: str, waiting: FactoryState, gate: str) -> tuple[str, None]:
    session.dropped_events += publish_gate_waiting(waiting, session.inp.RunId, session.inp.TaskId)
    await _teardown_sandbox(session)
    await session.api.suspend_gate(
        session.inp.RunId, session.inp.CycleNumber, build_suspend_payload(session, node_id, waiting, gate),
    )
    return "suspended", None


async def _suspend_nested(session: CycleSession, node_id: str, pause: dict) -> tuple[str, None]:
    session.state = _apply_patch(session.state, {"nested_pause": pause})
    waiting = restore_state(session.state, innermost(pause))
    return await _suspend_run(session, node_id, waiting, pause_path(node_id, pause))


async def _run_node_and_checkpoint(
    session: CycleSession, node: dict, node_runner: NodeRunner,
) -> tuple[str, str | None]:
    node_id = node["id"]
    count = session.node_counts.get(node_id, 0) + 1
    session.node_counts[node_id] = count
    session.dropped_events += publish_node_started(session.inp.RunId, session.inp.TaskId, node_id, count)
    started_at = datetime.now(timezone.utc).isoformat()
    result = await execute_closure_node(session, node, node_runner)
    completed_at = datetime.now(timezone.utc).isoformat()
    if result.agent_output:
        session.agent_output.append(result.agent_output)
    if result.pause:
        return await _suspend_nested(session, node_id, result.pause)
    session.state = _apply_patch(session.state, result.patch)
    nxt = _resolve_next_or_none(session, node_id)
    next_id = None if nxt in (None, "END") else nxt
    payload = build_checkpoint_payload(
        lease_token=str(session.claim["lease_token"]), node_id=node_id,
        node_status="failed" if session.state.get("error") else "completed",
        output=result.agent_output, started_at=started_at, completed_at=completed_at,
        commit_sha=result.patch.get("last_commit_sha"), metadata=result.metadata,
        next_node_id=next_id, state=session.state,
    )
    await session.api.checkpoint(session.inp.RunId, session.inp.CycleNumber, payload)
    if nxt is None:
        return "unrouted", None
    session.dropped_events += publish_node_completed(
        session.graph, session.inp.RunId, session.inp.TaskId, node_id, nxt,
    )
    return "continue", next_id


async def _handle_suspending_node(session: CycleSession, node: dict) -> tuple[str, str | None]:
    node_id = node["id"]
    if session.gate_decision is None:
        return await _suspend_run(session, node_id, session.state, node_id)

    now = datetime.now(timezone.utc).isoformat()
    decision = session.gate_decision
    session.gate_decision = None
    session.state = _apply_patch(session.state, gate_decision_patch(decision))
    nxt = _resolve_next_or_none(session, node_id)
    next_id = None if nxt in (None, "END") else nxt
    payload = build_checkpoint_payload(
        lease_token=str(session.claim["lease_token"]), node_id=node_id,
        node_status="completed" if session.state.get("gate_passed") else "failed",
        output=None, started_at=now, completed_at=now, commit_sha=None, metadata=None,
        next_node_id=next_id, state=session.state,
    )
    await session.api.checkpoint(session.inp.RunId, session.inp.CycleNumber, payload)
    return ("unrouted", None) if nxt is None else ("continue", next_id)


async def _walk_cycle(session: CycleSession, node_runner: NodeRunner) -> str:
    current: str | None = session.inp.ResumeNodeId or session.inp.Closure["entry_node"]
    last_node = current
    steps = 0
    while current:
        steps += 1
        if steps > MAX_PIPELINE_STEPS:
            raise RuntimeError(f"Cycle exceeded {MAX_PIPELINE_STEPS} steps — routing bug")
        node = session.nodes_by_id[current]
        last_node = current
        action, nxt = (
            await _handle_suspending_node(session, node)
            if suspends(node)
            else await _run_node_and_checkpoint(session, node, node_runner)
        )
        if action == "suspended":
            return "suspended"
        if action == "unrouted":
            return await _finish_cycle(session, "failed", last_node)
        current = nxt
    outcome = "failed" if session.state.get("error") else "ok"
    return await _finish_cycle(session, outcome, last_node)


async def _finish_cycle(session: CycleSession, outcome: str, terminal_node: str | None, error: str | None = None) -> str:
    session.state = finalize_cycle_observability(session.state, outcome)
    kept = await mark_sandbox_kept(session, outcome)
    payload = with_kept_sandbox(build_complete_payload(session, outcome, terminal_node, error), kept)
    await hand_over_kept_sandbox(session, kept, await session.api.complete(session.inp.RunId, session.inp.CycleNumber, payload))
    return outcome


async def _initialize_holding_lease(inp, api: CycleApiClient, lease_token: str, interval_s: float) -> FactoryState:
    """Setup (clone, sandbox start) can outlast the lease, so it heartbeats like the walk does."""
    setup_task = asyncio.create_task(initialize_cycle_state(inp))
    hb_task = asyncio.create_task(heartbeat_loop(api, inp.RunId, inp.CycleNumber, lease_token, interval_s, setup_task))
    try:
        return await setup_task
    finally:
        hb_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await hb_task


async def _fail_setup(api: CycleApiClient, claim: dict, inp, exc: Exception) -> str:
    err = f"{type(exc).__name__}: {exc}"
    logger.warning("Cycle setup failed fast", extra={"run_id": inp.RunId, "error": err})
    await api.complete(inp.RunId, inp.CycleNumber, build_setup_failure_payload(str(claim["lease_token"]), inp.ResumeNodeId, err))
    return "failed"


async def run_claimed_cycle(
    claim: dict, api: CycleApiClient, *,
    heartbeat_interval_s: float = DEFAULT_HEARTBEAT_INTERVAL_S, node_runner: NodeRunner = run_cycle_node,
) -> str:
    """Execute one claimed cycle end-to-end; returns 'ok', 'failed', 'suspended', or 'cancelled'."""
    inp = claim_to_cycle_input(claim)
    graph = build_graph_from_closure(inp.Closure)
    gate_decision = inp.StateJson.pop("gate_decision", None) if isinstance(inp.StateJson, dict) else None
    try:
        state = await _initialize_holding_lease(inp, api, str(claim["lease_token"]), heartbeat_interval_s)
    except asyncio.CancelledError:
        return "cancelled"
    except (NonRetryableCycleError, RuntimeError, ValueError, OSError, LookupError, TypeError) as exc:
        return await _fail_setup(api, claim, inp, exc)
    session = CycleSession(
        api=api, claim=claim, inp=inp, graph=graph,
        nodes_by_id={n["id"]: n for n in inp.Closure["nodes"]},
        declared_outputs=list(inp.Closure.get("outputs") or []),
        state=state, gate_decision=gate_decision if isinstance(gate_decision, dict) else None,
    )
    walk_task = asyncio.create_task(_walk_cycle(session, node_runner))
    hb_task = asyncio.create_task(heartbeat_loop(
        api, inp.RunId, inp.CycleNumber, str(claim["lease_token"]), heartbeat_interval_s, walk_task,
    ))
    try:
        return await walk_task
    except asyncio.CancelledError:
        return "cancelled"
    except LeaseError as exc:
        logger.warning("Cycle lease ended during walk", extra={"run_id": inp.RunId, "error": str(exc)})
        return "cancelled"
    except STEP_CRASHES as exc:
        error = await save_work_after_crash(session, f"{type(exc).__name__}: {exc}", node_runner)
        await _finish_cycle(session, "failed", inp.ResumeNodeId, error=error)
        return "failed"
    finally:
        hb_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await hb_task
        await _teardown_sandbox(session)
