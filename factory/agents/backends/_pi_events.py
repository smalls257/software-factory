"""PI RPC event parsing and per-event state accumulation."""

from __future__ import annotations

import json
import os

from factory.agents.backends._pi_logging import logger


# ── RPC event handling ────────────────────────────────────────────────────────

def _parse_stdout_event(raw_line: str, callback) -> dict | None:
    """Parse one stdout line → event dict, or None to skip."""
    line = raw_line.strip()
    if not line:
        return None
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        if callback:
            try:
                callback({"type": "_raw", "text": raw_line, "stream": "stdout"})
            # Boundary: callback is user-supplied; we cannot know its failure
            # modes. Log the type so genuine bugs in the callback are visible
            # but PI's stdout pipe keeps draining.
            except Exception as exc:
                logger.exception("expected boundary failure: %s", type(exc).__name__)
        return None


def _on_message_update(event: dict, state: dict) -> None:
    inner = event.get("assistantMessageEvent") or {}
    if inner.get("type") == "text_delta":
        delta = inner.get("delta", "")
        if delta:
            state["text_chunks"].append(delta)


def _on_agent_end(_event: dict, state: dict) -> None:
    state["status"] = "completed"


def _on_error_event(event: dict, state: dict) -> None:
    state["status"] = "error"
    msg = event.get("message") or event.get("error") or str(event)
    state["text_chunks"].append(f"\n[PI error] {msg}\n")


def _on_turn_end(event: dict, state: dict) -> None:
    # One turn_end per LLM completion — counted against PI_MAX_TURNS.
    state["turns"] = state.get("turns", 0) + 1
    usage = (event.get("message") or {}).get("usage") or {}
    state["tokens"] += usage.get("totalTokens", 0) or (
        usage.get("input", 0) + usage.get("output", 0)
    )


def _on_auto_retry_end(event: dict, state: dict) -> None:
    if event.get("success"):
        return
    attempts = event.get("attempt", 0)
    reason = event.get("finalError") or "unknown provider error"
    state.setdefault("provider_errors", []).append(f"after {attempts} attempts: {reason}")


def _on_tool_start(_event: dict, state: dict) -> None:
    if state.get("post_submit_abort_sent"):
        state["post_submit_tool_calls"] = state.get("post_submit_tool_calls", 0) + 1


def _on_tool_end(event: dict, state: dict) -> None:
    if event.get("isError"):
        state.setdefault("tool_validation_errors", []).append(_tool_validation_error_text(event))


_EVENT_ACCUMULATORS = {
    "message_update": _on_message_update,
    "agent_end": _on_agent_end,
    "error": _on_error_event,
    "turn_end": _on_turn_end,
    "auto_retry_end": _on_auto_retry_end,
    "tool_execution_start": _on_tool_start,
    "tool_execution_end": _on_tool_end,
}


def _accumulate_state(event: dict, event_type: str | None, state: dict) -> None:
    """Extract text and token counts from PI RPC events into mutable state."""
    handler = _EVENT_ACCUMULATORS.get(event_type or "")
    if handler:
        handler(event, state)


_SCHEMA_REFUSAL = "Validation failed for tool"  # pi-ai's own wording, in utils/validation.js


def _tool_validation_error_text(event: dict) -> str:
    """Format a failed tool_execution_end event: tool name plus AJV's message.

    AJV's message (built in pi-ai's validate_tool_arguments) already names the
    offending field and echoes the received arguments, so it is preserved
    verbatim rather than re-derived.
    """
    tool_name = event.get("toolName") or "<unknown tool>"
    content = (event.get("result") or {}).get("content") or []
    text = next((c.get("text", "") for c in content if c.get("type") == "text"), "")
    return f"{tool_name}: {text}" if text else f"{tool_name}: tool call rejected"


_EVENT_TRACE = os.environ.get("FACTORY_PI_EVENT_TRACE") == "1"


def _trace_event(event: dict, event_type: str | None, seen: set[str]) -> None:
    """Log PI's RPC event stream when FACTORY_PI_EVENT_TRACE=1.

    _accumulate_state recognises only agent_end/error/turn_end; every other
    event type is silently discarded, so an abort or retry-exhaustion that PI
    reports under a name we don't handle leaves status at its default. Tracing
    is the only way to see which events actually arrive before deciding what a
    run's terminal status should be. Each type is logged once, except failure
    -shaped events which are logged in full every time.
    """
    if not _EVENT_TRACE:
        return
    name = event_type or "<none>"
    if any(k in name for k in ("error", "abort", "retry", "cancel")):
        logger.warning("PI event %s: %s", name, str(event)[:400])
    elif name == "tool_execution_start":
        # Logged EVERY time, unlike other event types: an agent re-running the
        # same command with the same arguments is the signature of a stuck loop,
        # and that is invisible if only the first occurrence is recorded.
        logger.info("PI tool: %s", _tool_fingerprint(event))
    elif name == "tool_execution_end":
        # Logged every time, paired with its start by toolCallId: a run with three submit starts and
        # post_submit_tool_calls == 0 could not be explained while only the first end was recorded.
        # The reason rides along on failures: thirty failed edits in a row could not be explained
        # from isError alone, and the run record keeps none of it.
        reason = f" reason={_tool_validation_error_text(event)[:300]!r}" if event.get("isError") else ""
        logger.info(
            "PI tool end: %s isError=%s toolCallId=%s%s",
            event.get("toolName") or "<unknown>", event.get("isError"), event.get("toolCallId"), reason,
        )
    elif name not in seen:
        seen.add(name)
        logger.info("PI event (first seen): %s", name)


def _tool_fingerprint(event: dict) -> str:
    """Name plus a bounded argument echo, so repeat invocations are comparable."""
    tool = event.get("toolName") or event.get("name") or "<unknown>"
    args = event.get("args") or event.get("arguments") or event.get("input") or ""
    return f"{tool} {str(args)[:160]}"


def _was_refused_by_schema(event: dict) -> bool:
    """The report never reached the submit tool: pi checked its arguments first and said no.

    Ending the turn here threw away a finished piece of work over, say, a summary that ran long.
    The agent never saw the reason, and a new attempt began from nothing. The turn budget still
    bounds an agent that cannot get it right.
    """
    return bool(event.get("isError")) and _SCHEMA_REFUSAL in _tool_validation_error_text(event)
