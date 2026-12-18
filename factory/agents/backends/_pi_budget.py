"""PI turn-budget supervision: stop a run that exhausts its turns or wall time, or exits early."""

from __future__ import annotations

import logging
import time

import anyio

from factory.agents.backends._pi_outcomes import (
    BudgetOutcome,
    ProcessExitOutcome,
    TurnBudget,
)
from factory.agents.backends._pi_logging import logger


_TERMINAL_STATUSES = frozenset({"completed", "error", "budget_exceeded", "process_exited", "extension_failed"})


# pi's own wording (v0.57) when an -e extension throws at load; it prints this and carries on.
_EXTENSION_LOAD_FAILURE = "Failed to load extension"


def _record_extension_failure(state: dict, stderr_lines: list[str]) -> bool:
    failure = next((line.strip() for line in stderr_lines if _EXTENSION_LOAD_FAILURE in line), None)
    if failure is None:
        return False
    state["status"] = "extension_failed"
    state["extension_failure"] = failure
    return True


def _budget_outcome(turns: int, max_turns: int, elapsed: float, wall_seconds: int) -> BudgetOutcome | None:
    """Which budget (if any) is exhausted. Turns checked first — a fast-looping
    agent burns turns without burning much wall-clock time, so wall-clock alone
    would miss that stall shape for longer than necessary."""
    if turns >= max_turns:
        return BudgetOutcome(kind="turns", consumed=turns, limit=max_turns)
    if elapsed >= wall_seconds:
        return BudgetOutcome(kind="wall_clock_seconds", consumed=round(elapsed, 1), limit=wall_seconds)
    return None


def _warn_budget_progress(
    log_label: str, turns: int, max_turns: int, elapsed: float, wall_seconds: int, warned: set[float],
) -> None:
    """Log at 50%/90% consumption — the stall Sensor task #46 lacked entirely."""
    ratio = max(turns / max_turns if max_turns else 0.0, elapsed / wall_seconds if wall_seconds else 0.0)
    for threshold, level in ((0.5, logging.INFO), (0.9, logging.WARNING)):
        if ratio >= threshold and threshold not in warned:
            warned.add(threshold)
            logger.log(
                level, "PI turn budget[%s]: %.0f%% consumed (turns=%d/%d, elapsed=%.0fs/%ds)",
                log_label, ratio * 100, turns, max_turns, elapsed, wall_seconds,
            )


def _record_early_exit(state: dict, proc, stderr_lines: list[str]) -> bool:
    """Record a child that exited without ever reaching a terminal status.

    A killed or crashed pi never emits agent_end, so if the watchdog only
    polled state["status"] it would sit at "unknown" until the wall-clock
    budget elapsed — measured at the full 10s of a PI_TIMEOUT_SECONDS=10
    experiment for a process already dead in ~2s (task #65). proc is the
    ground truth the event stream cannot lie about.

    proc.returncode is set the instant the OS reaps the child — independent
    of whether _pipe_stdout has finished parsing the buffered trailing bytes.
    A successful run can be reaped before its own agent_end line is consumed,
    so returncode alone is not proof the run never finished (fix-i5). Only
    declare an early exit once stdout draining has reached EOF: at that point
    no more events can ever arrive, so "still not terminal" is the truth
    rather than a scheduling artifact.
    """
    if proc is None or proc.returncode is None:
        return False
    if not state.get("stdout_drained"):
        return False
    state["status"] = "process_exited"
    state["process_exit_outcome"] = ProcessExitOutcome(
        returncode=proc.returncode, stderr_tail="\n".join(stderr_lines[-20:]),
    )
    return True


async def _turn_budget_watchdog(
    state: dict, budget: TurnBudget, t0: float, scope: "anyio.CancelScope", log_label: str,
    proc=None, stderr_lines: list[str] | None = None,
) -> None:
    """Cancel the run when turns/wall-clock exceed budget, or the process
    already exited on its own (see _record_early_exit).

    Uses the group's own CancelScope (not a direct process kill) so sibling
    tasks unwind via anyio's normal Cancelled path instead of surfacing as
    unrelated errors (e.g. _send_stdin's ACK-wait racing a killed process).
    """
    warned: set[float] = set()
    while state.get("status") not in _TERMINAL_STATUSES:
        if _record_extension_failure(state, stderr_lines or []) or _record_early_exit(state, proc, stderr_lines or []):
            scope.cancel()
            return
        elapsed = time.monotonic() - t0
        turns = state["turns"]
        _warn_budget_progress(log_label, turns, budget.max_turns, elapsed, budget.wall_seconds, warned)
        outcome = _budget_outcome(turns, budget.max_turns, elapsed, budget.wall_seconds)
        if outcome is not None:
            state["status"] = "budget_exceeded"
            state["budget_outcome"] = outcome
            scope.cancel()
            return
        await anyio.sleep(1.0)
