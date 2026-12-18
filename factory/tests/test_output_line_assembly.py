"""Streaming deltas must reach the run transcript as whole lines, never one token per entry."""

from __future__ import annotations

from factory.output_adapters import LineAssembler, make_pi_output_callback
from factory.output_buffer import OutputBuffer


class _Ok:
    def raise_for_status(self) -> None:
        return None


def _collector():
    calls: list[tuple[str, str]] = []
    return calls, lambda text, stream: calls.append((text, stream))


def test_tokens_are_joined_until_a_newline():
    calls, write = _collector()
    assembler = LineAssembler(write)
    for token in ["The", " skills", " I", " was", "\nNext"]:
        assembler.feed(token, "stdout")
    assert calls == [("The skills I was\n", "stdout")]


def test_flush_emits_the_unfinished_line():
    calls, write = _collector()
    assembler = LineAssembler(write)
    assembler.feed("no newline yet", "stdout")
    assembler.flush()
    assert calls == [("no newline yet\n", "stdout")]


def test_streams_are_assembled_independently():
    calls, write = _collector()
    assembler = LineAssembler(write)
    assembler.feed("think", "thinking")
    assembler.feed("say\n", "stdout")
    assembler.feed("ing\n", "thinking")
    assert calls == [("say\n", "stdout"), ("thinking\n", "thinking")]


def test_runaway_line_without_newline_is_not_held_forever():
    calls, write = _collector()
    assembler = LineAssembler(write)
    assembler.feed("x" * LineAssembler.MAX_PENDING_CHARS, "stdout")
    assert len(calls) == 1


def test_callback_flushes_partial_text_before_a_tool_line(monkeypatch):
    monkeypatch.setattr("factory.output_buffer.requests.post", lambda *a, **k: _Ok())
    buf = OutputBuffer(run_id="r", node="n", api_base_url="http://x")
    cb = make_pi_output_callback(buf, [])
    cb({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "I will list"}})
    cb({"type": "tool_execution_start", "toolName": "ls", "args": {"path": "/"}})
    contents = [c["content"] for c in buf.buffer]
    assert contents[0] == "I will list\n"
    buf.close()


def test_close_flushes_text_that_never_saw_a_newline(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr("factory.output_buffer.requests.post", lambda url, json, **k: (sent.extend(json["chunks"]), _Ok())[1])
    buf = OutputBuffer(run_id="r", node="n", api_base_url="http://x")
    cb = make_pi_output_callback(buf, [])
    cb({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "final words"}})
    buf.close()
    assert [c["content"] for c in sent] == ["final words\n"]


def test_chunks_carry_the_cycle_that_produced_them(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr("factory.output_buffer.requests.post", lambda url, json, **k: (sent.extend(json["chunks"]), _Ok())[1])
    buf = OutputBuffer(run_id="r", node="n", api_base_url="http://x", cycle_number=3)
    buf.write("hello\n")
    buf.close()
    assert [c["cycle_number"] for c in sent] == [3]


def test_nested_and_top_level_nodes_are_tagged_with_the_run_cycle():
    from factory.composition.node_config import with_cycle_number

    assert with_cycle_number({"node_name": "coder"}, 2) == {"node_name": "coder", "cycle_number": 2}


def test_tool_call_banner_is_written_once_on_the_tool_stream():
    calls: list[tuple[str, str]] = []

    class _Buf:
        def write(self, text, stream="stdout"):
            calls.append((text, stream))

        def add_close_hook(self, hook):
            pass

    cb = make_pi_output_callback(_Buf(), [])
    cb({"type": "tool_execution_start", "toolName": "ls", "args": {"path": "/"}})
    banners = [(t, s) for t, s in calls if t.startswith("→")]
    assert [s for _, s in banners] == ["tool"]
