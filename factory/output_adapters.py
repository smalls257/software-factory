"""Event → buffer translation callbacks for PI agent output streaming."""
from __future__ import annotations


def tool_summary(name: str, inp: dict) -> str:
    """One-line summary of a tool_use input."""
    for key in ("command", "cmd", "path", "file_path", "url"):
        if key in inp:
            return f"{name}: {str(inp[key])[:200]}"
    return f"{name}: {str(inp)[:120]}"


def pi_result_text(result: object) -> str:
    """Extract plain text from a PI tool result (content array or plain string)."""
    if isinstance(result, dict):
        content = result.get("content") or []
        if isinstance(content, list):
            return " ".join(c.get("text", "") for c in content if c.get("type") == "text").strip()
        return result.get("output", "") or str(result)
    return str(result).strip()


class LineAssembler:
    """Turn token-sized streaming deltas into whole log lines.

    The engine emits one delta per token; forwarding each as its own log entry
    fragments the run transcript ("The", " skills", " I"). Deltas are held per
    stream until a newline arrives, so the stored transcript reads as statements.
    """

    MAX_PENDING_CHARS = 4000  # a runaway no-newline stream must not buffer forever

    def __init__(self, write) -> None:
        self._write = write
        self._pending: dict[str, str] = {}

    def feed(self, delta: str, stream: str) -> None:
        text = self._pending.pop(stream, "") + delta
        lines = text.split("\n")
        for line in lines[:-1]:
            self._write(line + "\n", stream)
        tail = lines[-1]
        if len(tail) >= self.MAX_PENDING_CHARS:
            self._write(tail, stream)
        elif tail:
            self._pending[stream] = tail

    def flush(self) -> None:
        """Emit unfinished lines so a turn that ends mid-line loses nothing."""
        pending, self._pending = self._pending, {}
        for stream, tail in pending.items():
            self._write(tail + "\n", stream)


_FLUSHING_EVENTS = frozenset({
    "tool_execution_start", "tool_execution_end", "error", "message_end", "turn_end", "agent_end", "_raw",
})


def make_pi_output_callback(buffer, chunks: list[str]):
    """Build a PI RPC event callback that writes to buffer and accumulates chunks."""
    assembler = LineAssembler(buffer.write)
    buffer.add_close_hook(assembler.flush)

    def _on_event(event: dict) -> None:
        event_type = event.get("type")
        if event_type in _FLUSHING_EVENTS:
            assembler.flush()
        if event_type == "_raw":
            buffer.write(event.get("text", ""), event.get("stream", "stderr"))
        elif event_type == "message_update":
            inner = event.get("assistantMessageEvent") or {}
            inner_type = inner.get("type")
            if inner_type == "text_delta":
                delta = inner.get("delta", "")
                if delta:
                    chunks.append(delta)
                    assembler.feed(delta, "stdout")
            elif inner_type == "thinking_delta":
                delta = inner.get("delta", "")
                if delta:
                    assembler.feed(delta, "thinking")
        elif event_type == "tool_execution_start":
            name = event.get("toolName", "tool")
            args = event.get("args") or {}
            line = f"→ {tool_summary(name, args)}\n"
            # Once, on the tool stream only: a stderr copy made every call show twice
            # in the log viewer, and nothing reads the mirrored line.
            buffer.write(line, "tool")
        elif event_type == "tool_execution_end":
            text = pi_result_text(event.get("result"))
            if text:
                buffer.write((text[:2000] + "\n…\n" if len(text) > 2000 else text + "\n"), "tool")
        elif event_type == "error":
            msg = event.get("message") or event.get("error") or str(event)
            buffer.write(f"[PI error] {msg}\n", "stderr")
    return _on_event
