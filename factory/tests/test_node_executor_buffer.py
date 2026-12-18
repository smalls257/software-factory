"""OPS-2 (buffer thread never leaks) and OPS-1 (generic agent runs leave a transcript)."""

from __future__ import annotations

import asyncio
import threading

import pytest

import factory.node_executor as ne
from factory.agents.backends.pi import _current_output_callback


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    monkeypatch.setattr("factory.output_buffer.requests.post", lambda *a, **k: None)


def _run(node_name: str, config_extra: dict | None = None):
    return asyncio.run(ne.run_cycle_node(
        {"task": "t", "workspace": "/tmp"},
        run_id="run-buf",
        node_config={"node_name": node_name, "node_type": "gate", "function_ref": "x.y", **(config_extra or {})},
    ))


def test_buffer_flush_thread_does_not_outlive_a_successful_node(monkeypatch):
    monkeypatch.setattr(ne, "load_node_function", lambda ref: (lambda state: {}))
    before = threading.active_count()
    for i in range(20):
        _run(f"n{i}")
    assert threading.active_count() == before


def test_buffer_flush_thread_does_not_outlive_a_failing_node(monkeypatch):
    def boom(state):
        raise RuntimeError("boom")

    monkeypatch.setattr(ne, "load_node_function", lambda ref: boom)
    before = threading.active_count()
    for i in range(5):
        with pytest.raises(Exception):
            _run(f"n{i}", {"gate_policy": "fail_open"})
    assert threading.active_count() == before


class _RecordingBuffer:
    instances: list = []

    def __init__(self, run_id, node="", cycle_number=None):
        self.writes: list[tuple[str, str]] = []
        self.closed = False
        self.close_hooks: list = []
        _RecordingBuffer.instances.append(self)

    def add_close_hook(self, hook):
        self.close_hooks.append(hook)

    def write(self, content, stream="stdout"):
        self.writes.append((stream, content))

    def close(self):
        for hook in self.close_hooks:
            hook()
        self.closed = True


def _generic_config():
    return {"node_name": "analyst", "node_type": "agent", "system_prompt": "s", "task_prompt_template": "t"}


def test_generic_agent_run_records_streamed_output_chunks(monkeypatch):
    _RecordingBuffer.instances = []
    monkeypatch.setattr(ne, "OutputBuffer", _RecordingBuffer)

    async def streaming_agent(state, config, *, run_id=None):
        _current_output_callback()({
            "type": "message_update",
            "assistantMessageEvent": {"type": "text_delta", "delta": "thinking aloud"},
        })
        return {"agent_output": "thinking aloud"}

    monkeypatch.setattr(ne, "run_generic_agent", streaming_agent)
    asyncio.run(ne.run_cycle_node({"task": "t"}, run_id="r", node_config=_generic_config()))
    buffer = _RecordingBuffer.instances[0]
    assert ("stdout", "thinking aloud\n") in buffer.writes
    assert buffer.closed


def test_generic_agent_submit_payload_becomes_step_output_when_no_text_streamed(monkeypatch):
    _RecordingBuffer.instances = []
    monkeypatch.setattr(ne, "OutputBuffer", _RecordingBuffer)

    async def submit_only_agent(state, config, *, run_id=None):
        return {"agent_output": "", "summary": "done", "files_changed": ["a.py"]}

    monkeypatch.setattr(ne, "run_generic_agent", submit_only_agent)
    out = asyncio.run(ne.run_cycle_node({"task": "t"}, run_id="r", node_config=_generic_config()))
    assert '"summary": "done"' in out.agent_output
    assert any('"summary": "done"' in text for _, text in _RecordingBuffer.instances[0].writes)
