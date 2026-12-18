"""Hands a failed run's sandbox to a person instead of deleting it, when the run asked for that."""

from __future__ import annotations

import asyncio
import logging
import subprocess
from datetime import timezone

from factory.agent_workspace.kept_sandbox import (
    KEEP_PARAM, KeptSandbox, can_keep_sandbox, cannot_keep_reason, keep_sandbox,
)
from factory.cycle_checkpoint import CycleSession
from factory.pipeline_setup import cleanup_cycle_sandbox
from factory.result import Err, Ok, Result

logger = logging.getLogger(__name__)

_NOT_KEPT = "sandbox was not kept"
# Mirrors CompleteResponse.kept_sandbox_recorded in WorkerCycleContracts.cs.
RECORDED_KEY = "kept_sandbox_recorded"


async def mark_sandbox_kept(session: CycleSession, outcome: str) -> Result[KeptSandbox] | None:
    """None means keeping was not in play; Err means it was asked for and could not be done."""
    container_id = session.state.get("container_id")
    if outcome != "failed" or not container_id:
        return None
    asked = _keep_requested(session.inp.BoundParams.get(KEEP_PARAM))
    if isinstance(asked, Err) or not asked:
        return asked or None
    if not can_keep_sandbox():
        # An Err, not a log line: the person who asked is waiting for a Connect button that never comes.
        return Err(cannot_keep_reason())
    return await _keep_off_the_event_loop(container_id, session.inp.RunId)


def with_kept_sandbox(payload: dict, kept: Result[KeptSandbox] | None) -> dict:
    """Always carries `kept_sandbox`; a failed keep is added to the run error so a person sees it."""
    match kept:
        case Ok(sandbox):
            expires_at = sandbox.expires_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            return {**payload, "kept_sandbox": {"name": sandbox.name, "expires_at": expires_at}}
        case Err(reason):
            error = "\n".join(filter(None, [payload.get("error"), f"{_NOT_KEPT}: {reason}"]))
            return {**payload, "error": error, "failure_reason": {"error": error}, "kept_sandbox": None}
        case _:
            return {**payload, "kept_sandbox": None}


async def hand_over_kept_sandbox(session: CycleSession, kept: Result[KeptSandbox] | None, answer: dict) -> None:
    """Skip the destroy only when the orchestrator says it stored the kept record.

    Any other answer leaves `sandbox_cleaned` false, so the normal teardown deletes the marked
    sandbox: a Codespace nothing records is one nobody can find or release.
    """
    if not isinstance(kept, Ok):
        return
    if not _record_confirmed(answer):
        _warn_unrecorded(session, kept.value, answer)
        return
    session.sandbox_cleaned = True
    # No ids means no destroy, but the run is still unregistered and its sandbox mode restored.
    await cleanup_cycle_sandbox(None, None, session.inp.RunId)


def _record_confirmed(answer: dict) -> bool:
    ends_failed = answer.get("decision") == "stop" and answer.get("final_status") == "failed"
    return ends_failed and answer.get(RECORDED_KEY) is True


def _warn_unrecorded(session: CycleSession, sandbox: KeptSandbox, answer: dict) -> None:
    if answer.get(RECORDED_KEY) is False:
        logger.warning(
            "Orchestrator did not store the kept sandbox %s; destroying it",
            sandbox.name, extra={"run_id": session.inp.RunId},
        )


def _keep_requested(value: object) -> bool | Err:
    if value is None or value is False:
        return False
    if value is True:
        return True
    text = value.strip().lower() if isinstance(value, str) else None
    if text in ("true", "false"):
        return text == "true"
    return Err(f"{KEEP_PARAM} must be true or false, got {value!r}")


async def _keep_off_the_event_loop(container_id: str, run_id: str) -> Result[KeptSandbox]:
    try:
        return await asyncio.to_thread(keep_sandbox, container_id, run_id)
    # SubprocessError: a hung `gh codespace edit` raises TimeoutExpired, which must not skip `complete`.
    # The Err leaves the sandbox unmarked-as-kept, so the cycle's teardown deletes it even if the rename landed.
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        logger.exception("Keeping the sandbox raised", extra={"run_id": run_id})
        return Err(f"{type(exc).__name__}: {exc}")
