"""PI run supervision: task wiring, kill-if-needed, and the result built from a finished run."""

from __future__ import annotations

import asyncio
import os
import subprocess
import time

import anyio

from factory.agents.backends._pi_budget import (
    _turn_budget_watchdog,
)
from factory.agents.backends._pi_io import (
    _pipe_stderr,
    _pipe_stdout,
)
from factory.agents.backends._pi_outcomes import (
    PIResult,
    TurnBudget,
    ZeroTokenOutcome,
)
from factory.agents.backends._pi_process import (
    _kill_proc_tree,
    _record_active_process,
)
from factory.agents.backends._pi_stdin import (
    _send_stdin,
    _stdin_watchdog,
)
from factory.agents.backends._pi_logging import logger


PI_TIMEOUT_SECONDS = int(os.environ.get("PI_TIMEOUT_SECONDS", "1800"))


def _start_pi_tasks(
    tg, proc, commands, callback, state, stderr_lines, output_file, budget, budget_scope, log_label,
    terminal_tool_name=None,
) -> None:
    """Launch the five concurrent tasks that drive one PI subprocess attempt."""
    has_set_model = any(c.get("type") == "set_model" for c in commands)
    set_model_acked = anyio.Event() if has_set_model else None
    tg.start_soon(_send_stdin, proc.stdin, commands, set_model_acked)
    tg.start_soon(_stdin_watchdog, proc.stdin, output_file, state, proc)
    tg.start_soon(
        _pipe_stdout, proc.stdout, callback, state, set_model_acked, proc.stdin, terminal_tool_name,
    )
    tg.start_soon(_pipe_stderr, proc.stderr, callback, stderr_lines)
    tg.start_soon(
        _turn_budget_watchdog, state, budget, time.monotonic(), budget_scope, log_label,
        proc, stderr_lines,
    )


async def _kill_if_needed(proc, isolation, timed_out: bool, cut_short: bool) -> None:
    if timed_out or cut_short:
        _kill_proc_tree(proc.pid, isolation)
        await proc.wait()


async def _run_pi_io(
    proc, commands: list[dict], callback, stderr_lines: list[str], state: dict,
    budget: TurnBudget, log_label: str, isolation, output_file: str | None,
    terminal_tool_name: str | None = None,
) -> tuple[bool, bool]:
    """Drive one PI attempt to completion; return (timed_out, budget_exceeded).

    Two independent kill paths share the task group: the outer
    PI_TIMEOUT_SECONDS wall (unbounded-hang safety net, unchanged) and the
    inner turn/wall-clock budget (task #46's earlier Sensor, with a named
    reason attached instead of a blunt kill with no diagnosis).
    """
    budget_scope = anyio.CancelScope()
    timed_out = False
    try:
        with anyio.fail_after(PI_TIMEOUT_SECONDS):
            with budget_scope:
                async with anyio.create_task_group() as tg:
                    _start_pi_tasks(tg, proc, commands, callback, state, stderr_lines,
                                     output_file, budget, budget_scope, log_label,
                                     terminal_tool_name)
    except TimeoutError:
        timed_out = True
        logger.warning("PI timed out after %ds — killing", PI_TIMEOUT_SECONDS)
    budget_exceeded = state.get("status") == "budget_exceeded"
    cut_short = budget_exceeded or state.get("status") == "extension_failed"
    await _kill_if_needed(proc, isolation, timed_out, cut_short)
    return timed_out, budget_exceeded


def tokens_per_turn(tokens: int, turns: int) -> float:
    """Tokens spent per LLM completion — the diagnostic fork between a
    repetition/retry loop (many cheap turns, low ratio) and context
    accumulation (few expensive turns, high ratio). A process that exits
    before any turn_end (PIProcessExitedEarly) has turns=0; report 0.0
    rather than raising, since "no turns observed" is itself a valid,
    diagnosable fact (fix #33).
    """
    return tokens / turns if turns else 0.0


def _zero_token_outcome(status: str, tokens: int, turns: int) -> ZeroTokenOutcome | None:
    """Zero tokens is only anomalous once PI actually reaches a terminal
    agent_end — a run that never got there (process_exited, budget_exceeded)
    already carries its own named outcome and must not double-report."""
    if status == "completed" and tokens == 0:
        return ZeroTokenOutcome(turns=turns)
    return None


def _exit_code(proc, state: dict) -> int:
    if state.get("killed_after_accepted_submit") and state.get("status") == "completed":
        return 0
    return proc.returncode or 0


def _build_pi_result(state: dict, stderr_lines: list[str], proc, timed_out: bool, budget_exceeded: bool) -> PIResult:
    status = "timeout" if timed_out else state["status"]
    returncode = 1 if (timed_out or budget_exceeded or status == "extension_failed") else _exit_code(proc, state)
    outcome = state.get("budget_outcome") if budget_exceeded else None
    process_exit_outcome = state.get("process_exit_outcome") if status == "process_exited" else None
    return PIResult(
        text="".join(state["text_chunks"]), tokens=state["tokens"], status=status,
        returncode=returncode, raw_stderr="".join(stderr_lines), turns=state.get("turns", 0),
        budget_outcome=outcome, process_exit_outcome=process_exit_outcome,
        tool_validation_errors=state.get("tool_validation_errors", []),
        provider_errors=state.get("provider_errors", []),
        zero_token_outcome=_zero_token_outcome(status, state["tokens"], state.get("turns", 0)),
        post_submit_tool_calls=state.get("post_submit_tool_calls", 0),
        extension_failure=state.get("extension_failure"),
    )


async def _run_subprocess_async(
    cmd: list[str],
    commands: list[dict],
    *,
    cwd: str | None,
    env: dict | None,
    callback,
    budget: TurnBudget,
    log_label: str,
    isolation=None,
    output_file: str | None = None,
    terminal_tool_name: str | None = None,
) -> PIResult:
    state: dict = {"text_chunks": [], "tokens": 0, "turns": 0, "status": "unknown"}
    stderr_lines: list[str] = []

    async with await anyio.open_process(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=cwd, env=env, start_new_session=True,
    ) as proc:
        _record_active_process(proc.pid, isolation)
        timed_out, budget_exceeded = await _run_pi_io(
            proc, commands, callback, stderr_lines, state, budget, log_label, isolation, output_file,
            terminal_tool_name,
        )

    _record_active_process(None, None)
    return _build_pi_result(state, stderr_lines, proc, timed_out, budget_exceeded)


def _run_subprocess(
    cmd: list[str],
    commands: list[dict],
    *,
    cwd: str | None,
    env: dict | None,
    callback,
    budget: TurnBudget,
    log_label: str,
    isolation=None,
    output_file: str | None = None,
    terminal_tool_name: str | None = None,
) -> PIResult:
    # Called from a thread pool executor — safe to run a fresh asyncio event loop.
    return asyncio.run(_run_subprocess_async(
        cmd, commands, cwd=cwd, env=env, callback=callback, budget=budget,
        log_label=log_label, isolation=isolation, output_file=output_file,
        terminal_tool_name=terminal_tool_name,
    ))
