"""CLI-engine `stream-json` JSONL parser and live callback forwarder.

Sensor principle: translates the CLI engine's streaming JSONL (`assistant`,
`stream_event`, `user` tool results, and terminal `result`) into the same
callback events and `PIResult` fields as `PIBackend` so `SessionDetailDrawer`,
`role_runner`, and Langfuse spans observe identical live telemetry.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from factory.agents.backends._cli_errors import classify_cli_error
from factory.agents.backends._cli_result import CliRunResult
from factory.agents.backends._cli_result import usage_tokens as _usage_tokens
from factory.engines.submit_staging import SUBMIT_SERVER_NAME

logger = logging.getLogger(__name__)
# The same switch as pi's event trace, so one setting traces whichever engine a run uses.
_EVENT_TRACE = os.environ.get("FACTORY_PI_EVENT_TRACE") == "1"
_SUBMIT_TOOL_PREFIX = f"mcp__{SUBMIT_SERVER_NAME}__"

def _fire_callback(callback: Callable[[dict], None] | None, event: dict[str, Any]) -> None:
    if callback is None:
        return
    try:
        callback(event)
    except Exception as exc:
        logger.warning("CLI stream callback error (%s)", type(exc).__name__)


def _extract_tool_result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return str(content or "")


@dataclass
class CliStreamAccumulator:
    """Stateful parser over one CLI-engine `stream-json` stdout stream."""

    text_chunks: list[str] = field(default_factory=list)
    raw_lines: list[str] = field(default_factory=list)
    message_tokens: dict[str, int] = field(default_factory=dict)
    result_tokens: int = 0
    assistant_turns: int = 0
    total_cost_usd: float | None = None
    result_turns: int = 0
    status: str = "unknown"
    result_text: str = ""
    streamed_turn_delta: bool = False
    tool_names: dict[str, str] = field(default_factory=dict)
    tool_validation_errors: list[str] = field(default_factory=list)
    provider_errors: list[str] = field(default_factory=list)

    def feed_line(self, raw_line: str, callback: Callable[[dict], None] | None = None) -> None:
        self.raw_lines.append(raw_line)
        stripped = raw_line.strip()
        if not stripped:
            return
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            _fire_callback(callback, {"type": "_raw", "text": raw_line, "stream": "stdout"})
            return
        if isinstance(event, dict):
            self._consume_event(event, callback)

    def _consume_event(self, event: dict[str, Any], callback: Callable[[dict], None] | None) -> None:
        handlers = {
            "stream_event": lambda e: self._on_stream_event(e.get("event") or {}, callback),
            "assistant": lambda e: self._on_assistant(e.get("message") or {}, callback),
            "user": lambda e: self._on_user(e.get("message") or {}, callback),
            "result": lambda e: self._on_result(e, callback),
            "error": lambda e: self._record_error(str(e.get("message") or e.get("error") or e), callback),
            "system": self._on_system,
        }
        if handler := handlers.get(str(event.get("type") or "")):
            handler(event)

    def _on_system(self, event: dict[str, Any]) -> None:
        """Record what this launch was actually given: an unconnected server's tools never reach the model."""
        if event.get("subtype") != "init":
            return
        servers = {str(s.get("name")): str(s.get("status")) for s in event.get("mcp_servers") or [] if isinstance(s, dict)}
        submit_offered = any(str(t).startswith(_SUBMIT_TOOL_PREFIX) for t in event.get("tools") or [])
        # A launch with no submit server (the risk scorer) never expects the tool; only a staged one that failed is news.
        log = logger.warning if SUBMIT_SERVER_NAME in servers and not submit_offered else logger.info
        log("CLI launch offered: submit_tool=%s mcp_servers=%s tools=%d", submit_offered, servers, len(event.get("tools") or []))

    def _on_stream_event(self, inner: dict[str, Any], callback: Callable[[dict], None] | None) -> None:
        delta = inner.get("delta") if inner.get("type") == "content_block_delta" and isinstance(inner.get("delta"), dict) else {}
        if delta.get("type") == "text_delta" and delta.get("text"):
            text = str(delta["text"])
            self.streamed_turn_delta = True
            self.text_chunks.append(text)
            _fire_callback(callback, {"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": text}})
        elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
            _fire_callback(callback, {"type": "message_update", "assistantMessageEvent": {"type": "thinking_delta", "delta": str(delta["thinking"])}})

    def _on_assistant(self, message: dict[str, Any], callback: Callable[[dict], None] | None) -> None:
        self.assistant_turns += 1
        self._record_message_tokens(message)
        for block in message.get("content") or []:
            if isinstance(block, dict):
                self._on_assistant_block(block, callback)
        self.streamed_turn_delta = False

    @property
    def turn_tokens(self) -> int:
        return sum(self.message_tokens.values())

    def _record_message_tokens(self, message: dict[str, Any]) -> None:
        # The CLI emits one assistant event per content block, each repeating the message's usage.
        key = str(message.get("id") or f"anonymous-{self.assistant_turns}")
        self.message_tokens[key] = max(self.message_tokens.get(key, 0), _usage_tokens(message.get("usage")))

    def _on_assistant_block(self, block: dict[str, Any], callback: Callable[[dict], None] | None) -> None:
        btype = block.get("type")
        if btype == "text" and block.get("text") and not self.streamed_turn_delta:
            text = str(block["text"])
            self.text_chunks.append(text)
            _fire_callback(callback, {"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": text}})
        elif btype == "thinking" and block.get("thinking") and not self.streamed_turn_delta:
            _fire_callback(callback, {"type": "message_update", "assistantMessageEvent": {"type": "thinking_delta", "delta": str(block["thinking"])}})
        elif btype == "tool_use":
            name, tid = str(block.get("name") or "tool"), str(block.get("id") or "")
            if tid:
                self.tool_names[tid] = name
            if _EVENT_TRACE:
                logger.info("CLI tool: %s %s", name, str(block.get("input"))[:400])
            _fire_callback(callback, {"type": "tool_execution_start", "toolName": name, "args": block.get("input") if isinstance(block.get("input"), dict) else {}, "toolCallId": tid})

    def _on_user(self, message: dict[str, Any], callback: Callable[[dict], None] | None) -> None:
        for block in message.get("content") or []:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            tid, is_err = str(block.get("tool_use_id") or ""), bool(block.get("is_error"))
            name, text = self.tool_names.get(tid, "tool"), _extract_tool_result_text(block.get("content")).strip()
            # Only a refused report is a rejection: a failing test command is ordinary work, and counting
            # it named "Bash: Exit code 1" as the reason a coder's report never arrived.
            if is_err and name.startswith(_SUBMIT_TOOL_PREFIX):
                self.tool_validation_errors.append(f"{name}: {text or 'tool call rejected'}")
            if _EVENT_TRACE:
                reason = f" reason={text[:300]!r}" if is_err else ""
                logger.info("CLI tool end: %s isError=%s%s", name, is_err, reason)
            _fire_callback(callback, {"type": "tool_execution_end", "toolName": name, "isError": is_err, "toolCallId": tid, "result": {"content": [{"type": "text", "text": text}]}})

    def _on_result(self, event: dict[str, Any], callback: Callable[[dict], None] | None) -> None:
        self.result_tokens = max(self.result_tokens, _usage_tokens(event.get("usage")))
        if isinstance(event.get("total_cost_usd"), (int, float)):
            self.total_cost_usd = float(event["total_cost_usd"])
        self.result_turns = int(event.get("num_turns") or self.result_turns or 0)
        if isinstance(event.get("result"), str):
            self.result_text = event["result"]
        subtype = str(event.get("subtype") or "")
        if subtype == "error_max_turns":
            self.status = "max_turns"
        elif event.get("is_error") or subtype.startswith("error"):
            self._record_error(str(event.get("result") or event.get("error") or event.get("errors") or subtype or "CLI engine error"), callback)
        else:
            self.status = "completed"

    def _record_error(self, message: str, callback: Callable[[dict], None] | None) -> None:
        self.status = "error"
        self.provider_errors.append(f"{classify_cli_error(message)}: {message}")
        _fire_callback(callback, {"type": "error", "message": message})

    def finalize(self, *, returncode: int, stderr_lines: list[str], timed_out: bool = False) -> CliRunResult:
        raw_stderr, raw_output = "".join(stderr_lines), "".join(self.raw_lines)
        tokens, turns = max(self.result_tokens, self.turn_tokens), (self.result_turns or self.assistant_turns)
        text = "".join(self.text_chunks) or (self.result_text if self.status == "completed" else "")
        status, rc = ("timeout", 1) if timed_out else (self.status, returncode)
        if not timed_out and rc != 0 and status not in ("error", "max_turns"):
            status = "error"
            if detail := (raw_stderr.strip() or self.result_text.strip() or raw_output.strip())[:400]:
                self.provider_errors.append(f"{classify_cli_error(detail)}: {detail}")
        return CliRunResult(
            text=text, tokens=tokens, status=status, returncode=rc, raw_stderr=raw_stderr, turns=turns,
            tool_validation_errors=list(self.tool_validation_errors), provider_errors=list(self.provider_errors), raw_output=raw_output,
            total_cost_usd=self.total_cost_usd,
        )
