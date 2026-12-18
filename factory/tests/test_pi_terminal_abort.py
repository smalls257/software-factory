"""Tests for tracker #109: a completed terminal submit must actually stop the
agent turn, not merely flag ctx.shutdown()'s shutdownRequested — which
rpc-mode.js (@mariozechner/pi-coding-agent) only checks between top-level RPC
commands, a boundary our invocation (one "prompt" command per attempt) never
crosses again before stdin close. The fix sends the documented `abort` RPC
command (docs/rpc.md) the moment the role's submit tool's tool_execution_end
is observed, from our own event loop in factory/agents/backends/_pi_io.py.

Stubs over mocks: the fake stdin records real-shaped bytes it was asked to
send; assertions read that recorded state, never a call count.
"""

from __future__ import annotations

import json

import anyio
import pytest

from factory.agents.backends.pi import (
    _abort_after_terminal_submit,
    _accumulate_state,
    _build_pi_result,
    _pipe_stdout,
)


class _RecordingStdin:
    """Real-shaped stand-in for anyio's stream: records every send() call's
    bytes so a test can assert on the abort command's actual JSON payload."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []

    async def send(self, data: bytes) -> None:
        self.sent.append(data)


def _submit_end(tool_name: str, *, is_error: bool = False) -> dict:
    return {"type": "tool_execution_end", "toolName": tool_name, "isError": is_error}


# ── _abort_after_terminal_submit — the trigger ─────────────────────────────────

@pytest.mark.anyio
async def test_sends_abort_when_terminal_submit_completes():
    stdin = _RecordingStdin()
    state: dict = {}
    await _abort_after_terminal_submit(
        _submit_end("submit_test_report"), state, stdin, "submit_test_report",
    )
    assert stdin.sent == [b'{"type": "abort"}\n']
    assert state["post_submit_abort_sent"] is True


@pytest.mark.anyio
async def test_sends_abort_even_when_the_submit_call_was_rejected():
    """The extension calls ctx.shutdown() on BOTH the accepted submit and any
    rejected repeat (see test_writer.ts's `if (firstReport)` branch) — a
    repeat surfaces as tool_execution_end(isError=True). Abort must still
    fire as a safety net in case an earlier abort's race was lost."""
    stdin = _RecordingStdin()
    state: dict = {}
    await _abort_after_terminal_submit(
        _submit_end("submit_test_report", is_error=True), state, stdin, "submit_test_report",
    )
    assert stdin.sent == [b'{"type": "abort"}\n']


@pytest.mark.anyio
async def test_a_report_the_schema_refused_leaves_the_agent_running_to_fix_it():
    stdin = _RecordingStdin()
    state: dict = {}
    refused = {**_submit_end("submit_test_report", is_error=True), "result": {"content": [{
        "type": "text",
        "text": 'Validation failed for tool "submit_test_report":\n  - summary: must NOT have more than 500 characters',
    }]}}

    await _abort_after_terminal_submit(refused, state, stdin, "submit_test_report")
    assert stdin.sent == []

    await _abort_after_terminal_submit(_submit_end("submit_test_report"), state, stdin, "submit_test_report")
    assert stdin.sent == [b'{"type": "abort"}\n']


@pytest.mark.anyio
async def test_ignores_unrelated_tool_completions():
    stdin = _RecordingStdin()
    state: dict = {}
    await _abort_after_terminal_submit(
        _submit_end("bash"), state, stdin, "submit_test_report",
    )
    assert stdin.sent == []
    assert "post_submit_abort_sent" not in state


@pytest.mark.anyio
async def test_ignores_non_tool_execution_end_events():
    stdin = _RecordingStdin()
    state: dict = {}
    await _abort_after_terminal_submit(
        {"type": "tool_execution_start", "toolName": "submit_test_report"},
        state, stdin, "submit_test_report",
    )
    assert stdin.sent == []


@pytest.mark.anyio
async def test_noop_when_no_terminal_tool_name_configured():
    """Roles/direct callers without a submit_tool (e.g. pull_request_risk_scorer) must see
    no behavior change — terminal_tool_name is opt-in, not a default."""
    stdin = _RecordingStdin()
    state: dict = {}
    await _abort_after_terminal_submit(
        _submit_end("submit_test_report"), state, stdin, None,
    )
    assert stdin.sent == []


@pytest.mark.anyio
async def test_sends_abort_only_once_per_run():
    """A second tool_execution_end for the same submit tool (the #103
    duplicate-submit trace) must not re-issue abort onto an already-aborting
    or closing stream."""
    stdin = _RecordingStdin()
    state: dict = {}
    await _abort_after_terminal_submit(
        _submit_end("submit_test_report"), state, stdin, "submit_test_report",
    )
    await _abort_after_terminal_submit(
        _submit_end("submit_test_report", is_error=True), state, stdin, "submit_test_report",
    )
    assert len(stdin.sent) == 1


# ── _accumulate_state — counting a lost race, not silently dropping it ────────

def test_tool_execution_start_before_abort_sent_is_not_counted():
    state = {"post_submit_abort_sent": False}
    _accumulate_state({"type": "tool_execution_start", "toolName": "bash"}, "tool_execution_start", state)
    assert state.get("post_submit_tool_calls", 0) == 0


def test_tool_execution_start_after_abort_sent_is_counted_as_waste():
    state = {"post_submit_abort_sent": True}
    _accumulate_state({"type": "tool_execution_start", "toolName": "bash"}, "tool_execution_start", state)
    _accumulate_state({"type": "tool_execution_start", "toolName": "read"}, "tool_execution_start", state)
    assert state["post_submit_tool_calls"] == 2


def test_post_submit_tool_calls_surfaces_on_pi_result():
    state = {
        "text_chunks": [], "tokens": 0, "turns": 1, "status": "completed",
        "post_submit_tool_calls": 3,
    }

    class _FakeProc:
        returncode = 0

    result = _build_pi_result(state, [], _FakeProc(), timed_out=False, budget_exceeded=False)
    assert result.post_submit_tool_calls == 3


# ── _pipe_stdout — the abort trigger wired into the real event loop ───────────

@pytest.mark.anyio
async def test_pipe_stdout_aborts_after_terminal_submit_and_counts_further_tool_calls():
    """End-to-end through the actual stdout-driven loop: a submit event
    triggers abort; any tool_execution_start arriving afterward (the model
    winning the race against abort) is recorded, never silently processed as
    ordinary work."""
    send_stream, receive_stream = anyio.create_memory_object_stream(max_buffer_size=10)
    async with send_stream:
        await send_stream.send(
            (json.dumps(_submit_end("submit_test_report")) + "\n").encode()
        )
        # Simulates the model winning the race: one more tool call slips in
        # before pi honours the abort.
        await send_stream.send(
            (json.dumps({"type": "tool_execution_start", "toolName": "bash"}) + "\n").encode()
        )

    stdin = _RecordingStdin()
    state: dict = {"text_chunks": [], "tokens": 0, "turns": 0, "status": "unknown"}
    await _pipe_stdout(
        receive_stream, None, state, stdin=stdin, terminal_tool_name="submit_test_report",
    )

    assert stdin.sent == [b'{"type": "abort"}\n']
    assert state["post_submit_tool_calls"] == 1
    assert state["stdout_drained"] is True


@pytest.mark.anyio
async def test_pipe_stdout_never_aborts_when_terminal_tool_never_called():
    send_stream, receive_stream = anyio.create_memory_object_stream(max_buffer_size=10)
    async with send_stream:
        await send_stream.send(
            (json.dumps({"type": "tool_execution_start", "toolName": "bash"}) + "\n").encode()
        )
        await send_stream.send((json.dumps({"type": "agent_end"}) + "\n").encode())

    stdin = _RecordingStdin()
    state: dict = {"text_chunks": [], "tokens": 0, "turns": 0, "status": "unknown"}
    await _pipe_stdout(
        receive_stream, None, state, stdin=stdin, terminal_tool_name="submit_test_report",
    )

    assert stdin.sent == []
    assert state.get("post_submit_tool_calls", 0) == 0
