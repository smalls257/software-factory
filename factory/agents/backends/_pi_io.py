"""PI subprocess pumps: stdout/stderr readers, the stdin sender, and the stdin watchdog."""

from __future__ import annotations

import json
from typing import AsyncIterator

import anyio

from factory.agents.backends._pi_events import (
    _EVENT_TRACE,
    _accumulate_state,
    _parse_stdout_event,
    _tool_validation_error_text,
    _trace_event,
    _was_refused_by_schema,
)
from factory.agents.backends._pi_logging import logger


# ── Subprocess lifecycle (anyio async — no drain threads) ─────────────────────

async def _iter_lines(stream) -> AsyncIterator[str]:
    """Yield decoded lines from an anyio ByteReceiveStream."""
    buf = b""
    async for chunk in stream:
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            yield line.decode("utf-8", errors="replace") + "\n"
    if buf:
        yield buf.decode("utf-8", errors="replace")


def _fire(callback, event: dict) -> None:
    try:
        callback(event)
    # Boundary: callback is user-supplied; we cannot know its failure modes.
    # Log the type so a buggy callback is visible without aborting the
    # subprocess pipe loop.
    except Exception as exc:
        logger.exception("expected boundary failure: %s", type(exc).__name__)


async def _send_abort(stdin) -> None:
    """Send the RPC `abort` command (docs/rpc.md) so a completed terminal
    submit genuinely ends the agent turn, instead of relying on
    ctx.shutdown()'s shutdownRequested flag — which rpc-mode.js only checks
    between top-level commands (checkShutdownRequested), and our invocation
    sends exactly one top-level "prompt" command per attempt, so that check
    never fires again before stdin close. `abort` is itself a documented
    top-level command that calls session.abort() directly, interrupting
    whatever turn is in flight (tracker #109 — the cause behind #103's
    duplicate-submit damage).

    Best-effort: stdin may already be closing via _stdin_watchdog's own
    completion race by the time this runs. That is a benign double-signal
    (both paths agree the run is over), not a failure to surface.
    """
    if _EVENT_TRACE:
        logger.info("PI abort: sending RPC abort command")
    try:
        await stdin.send((json.dumps({"type": "abort"}) + "\n").encode())
        if hasattr(stdin, "flush"):
            await stdin.flush()
        if _EVENT_TRACE:
            logger.info("PI abort: RPC abort command written to stdin")
    except (OSError, anyio.BrokenResourceError, anyio.ClosedResourceError) as exc:
        # Task #119: this used to swallow the failure with no trace at all —
        # if stdin was already gone, an operator investigating a later hang
        # had no way to know abort() never reached PI. Only the exception
        # TYPE is logged (task #120: a diagnostic that leaks credentials is a
        # security bug); neither OSError/anyio errors nor this message carry
        # any secret material.
        if _EVENT_TRACE:
            logger.warning(
                "PI abort: send failed (%s) — best-effort, ignored", type(exc).__name__,
            )


async def _abort_after_terminal_submit(
    event: dict, state: dict, stdin, terminal_tool_name: str | None,
) -> None:
    """Trigger a real turn-abort the moment the agent's submit tool completes.

    The tool arrives under its own name from a custom extension, or under the MCP adapter's
    prefixed name from the shared submit server. Matching on the name alone, independent of
    isError, catches both an accepted and a rejected repeat submit; a call refused before it
    ran is neither. Fires once per run: a second tool_execution_end for the same tool (the
    duplicate-submit case) must not re-issue abort onto an already-aborting or closed stream.
    """
    if terminal_tool_name is None or state.get("post_submit_abort_sent"):
        return
    if event.get("type") != "tool_execution_end":
        return
    if event.get("toolName") != terminal_tool_name:
        return
    if _was_refused_by_schema(event):
        logger.warning("PI submit refused, the agent can correct it: %s", _tool_validation_error_text(event)[:600])
        return
    state["post_submit_abort_sent"] = True
    await _send_abort(stdin)


async def _pipe_stdout(
    stream, callback, state: dict, set_model_acked: anyio.Event | None = None,
    stdin=None, terminal_tool_name: str | None = None,
) -> None:
    seen_event_types: set[str] = set()
    async for line in _iter_lines(stream):
        event = _parse_stdout_event(line, callback)
        if event is None:
            continue
        _trace_event(event, event.get("type"), seen_event_types)
        # Signal stdin sender that set_model was acknowledged so prompt can follow.
        if (set_model_acked is not None
                and not set_model_acked.is_set()
                and event.get("type") == "response"
                and event.get("command") == "set_model"):
            set_model_acked.set()
        _accumulate_state(event, event.get("type"), state)
        await _abort_after_terminal_submit(event, state, stdin, terminal_tool_name)
        if callback:
            _fire(callback, event)
    # EOF is the only proof every buffered byte (including a trailing
    # agent_end) has been parsed. _turn_budget_watchdog's early-exit check
    # (fix-i5) gates on this — proc.returncode alone races the OS reaping the
    # child ahead of this coroutine getting a scheduling turn, which would
    # otherwise report a successful run as PIProcessExitedEarly.
    state["stdout_drained"] = True


async def _pipe_stderr(stream, callback, lines_out: list[str]) -> None:
    async for line in _iter_lines(stream):
        lines_out.append(line)
        logger.debug("pi stderr: %s", line.rstrip())
        if callback:
            _fire(callback, {"type": "_raw", "text": line, "stream": "stderr"})
