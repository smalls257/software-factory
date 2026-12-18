"""A local model server that replays a fixed script, for the engine behavior suite (design D9).

Violation prevented: Black Box. Engines are compared by what they did, so the one thing the suite
must see for itself is what each engine sent its model: the tool list of every request and the
tool results it fed back. This double records both.

It speaks the two wire shapes the local llama server offers (chat completions for the `pi` engine,
Messages for the `cli` engine), streaming and not, and answers with real-shaped bodies. stdlib only,
so the suite adds no dependency. It is deliberately separate from `fake_model/server.py`, which
serves one wire and records nothing about tools.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from factory.tests._engine_observation import resolve_tool_name, wire_arguments


@dataclass(frozen=True)
class ToolCall:
    """The model calls a tool, named by capability; the server spells it the way the engine does."""

    capability: str
    arguments: dict


@dataclass(frozen=True)
class Text:
    content: str


@dataclass(frozen=True)
class HttpFailure:
    status: int
    code: str
    message: str


@dataclass(frozen=True)
class RecordedRequest:
    index: int
    wire: str
    model: str
    tool_names: tuple[str, ...]
    tool_results: tuple[str, ...]
    received_at: float = 0.0


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(block.get("text", "") for block in content or [] if isinstance(block, dict))


def _wire_of(path: str) -> str | None:
    if path.endswith("/chat/completions"):
        return "chat"
    return "messages" if path.endswith("/v1/messages") else None


def _tool_names(wire: str, body: dict) -> tuple[str, ...]:
    tools = body.get("tools") or []
    if wire == "chat":
        return tuple(tool["function"]["name"] for tool in tools)
    return tuple(tool["name"] for tool in tools)


def _chat_results(messages: list[dict]) -> tuple[str, ...]:
    trailing: list[str] = []
    for message in reversed(messages):
        if message.get("role") == "assistant":
            break
        if message.get("role") == "tool":
            trailing.insert(0, _text_of(message.get("content")))
    return tuple(trailing)


def _messages_results(messages: list[dict]) -> tuple[str, ...]:
    content = messages[-1].get("content") if messages else None
    blocks = content if isinstance(content, list) else []
    return tuple(_text_of(block.get("content")) for block in blocks if block.get("type") == "tool_result")


def _tool_results(wire: str, body: dict) -> tuple[str, ...]:
    messages = body.get("messages") or []
    return _chat_results(messages) if wire == "chat" else _messages_results(messages)


def _is_identity_probe(body: dict) -> bool:
    """The worker's preflight asks one model one question; it is not a turn of the script."""
    return body.get("messages") == [{"role": "user", "content": "ping"}] and "tools" not in body


def _sse(events: list[tuple[str, dict]], with_event_names: bool) -> bytes:
    lines = [f"event: {name}\ndata: {json.dumps(data)}\n\n" if with_event_names else f"data: {json.dumps(data)}\n\n"
             for name, data in events]
    return ("".join(lines) + ("" if with_event_names else "data: [DONE]\n\n")).encode()


def _chat_events(step: ToolCall | Text, name: str, call_id: str, model: str) -> list[tuple[str, dict]]:
    base = {"id": "chatcmpl-scripted", "object": "chat.completion.chunk", "model": model}
    usage = {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}
    if isinstance(step, Text):
        delta, finish = {"role": "assistant", "content": step.content}, "stop"
    else:
        call = {"index": 0, "id": call_id, "type": "function",
                "function": {"name": name, "arguments": json.dumps(step.arguments)}}
        delta, finish = {"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls"
    return [("chunk", {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}),
            ("chunk", {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}], "usage": usage})]


def _chat_body(step: ToolCall | Text, name: str, call_id: str, model: str) -> dict:
    chunk = _chat_events(step, name, call_id, model)[0][1]["choices"][0]["delta"]
    finish = "stop" if isinstance(step, Text) else "tool_calls"
    for call in chunk.get("tool_calls") or []:
        call.pop("index")
    return {"id": "chatcmpl-scripted", "object": "chat.completion", "model": model,
            "choices": [{"index": 0, "message": chunk, "finish_reason": finish}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}}


def _messages_block(step: ToolCall | Text, name: str, call_id: str) -> dict:
    if isinstance(step, Text):
        return {"type": "text", "text": step.content}
    return {"type": "tool_use", "id": call_id, "name": name, "input": step.arguments}


def _messages_body(step: ToolCall | Text, name: str, call_id: str, model: str) -> dict:
    return {"id": "msg_scripted", "type": "message", "role": "assistant", "model": model,
            "content": [_messages_block(step, name, call_id)], "stop_reason": "end_turn" if isinstance(step, Text) else "tool_use",
            "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 20}}


def _messages_events(step: ToolCall | Text, name: str, call_id: str, model: str) -> list[tuple[str, dict]]:
    final = _messages_body(step, name, call_id, model)
    start = {**final, "content": [], "stop_reason": None, "usage": {"input_tokens": 10, "output_tokens": 1}}
    block = _messages_block(step, name, call_id)
    opened = {**block, "input": {}} if block["type"] == "tool_use" else {"type": "text", "text": ""}
    delta = ({"type": "input_json_delta", "partial_json": json.dumps(step.arguments)} if isinstance(step, ToolCall)
             else {"type": "text_delta", "text": step.content})
    return [("message_start", {"type": "message_start", "message": start}),
            ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": opened}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta", "delta": {"stop_reason": final["stop_reason"], "stop_sequence": None},
                               "usage": {"output_tokens": 20}}),
            ("message_stop", {"type": "message_stop"})]


def _failure_body(wire: str, failure: HttpFailure) -> dict:
    if wire == "chat":
        return {"error": {"message": failure.message, "type": failure.code, "code": failure.code}}
    return {"type": "error", "error": {"type": failure.code, "message": failure.message}}


class ScriptedModelServer:
    """Answers the Nth model request with the Nth step; records what each request carried."""

    def __init__(self, steps: list[ToolCall | Text | HttpFailure], submit_tool: str, served_model: str = "scripted-model") -> None:
        self._steps, self._submit_tool, self._served_model = list(steps), submit_tool, served_model
        self._requests: list[RecordedRequest] = []
        self._canary_hits = 0
        self._lock = threading.Lock()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler_for(self))
        self._httpd.daemon_threads = True

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._httpd.server_address[1]}"

    @property
    def canary_url(self) -> str:
        """A page no scripted turn should fetch; a hit means a tool the agent never had was executed."""
        return f"{self.base_url}/canary"

    @property
    def requests(self) -> list[RecordedRequest]:
        with self._lock:
            return list(self._requests)

    @property
    def canary_hits(self) -> int:
        with self._lock:
            return self._canary_hits

    def __enter__(self) -> "ScriptedModelServer":
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def load_script(self, steps: list[ToolCall | Text | HttpFailure]) -> None:
        """Set the script after construction, because some steps need this server's own URLs."""
        with self._lock:
            self._steps = list(steps)

    def record_canary_hit(self) -> None:
        with self._lock:
            self._canary_hits += 1

    def models_listing(self) -> dict:
        return {"object": "list", "data": [{"id": self._served_model, "object": "model"}]}

    def take_turn(self, wire: str, body: dict) -> tuple[RecordedRequest, ToolCall | Text | HttpFailure]:
        with self._lock:
            index = len(self._requests)
            record = RecordedRequest(index, wire, str(body.get("model") or ""), _tool_names(wire, body),
                                     _tool_results(wire, body), time.monotonic())
            self._requests.append(record)
        step = self._steps[index] if index < len(self._steps) else Text("scripted turns exhausted")
        return record, step

    def render(self, wire: str, record: RecordedRequest, step: ToolCall | Text, streaming: bool) -> tuple[str, bytes]:
        name = (resolve_tool_name(step.capability, list(record.tool_names), self._submit_tool, wire)
                if isinstance(step, ToolCall) else "")
        call_id, model = f"call_{record.index}", self._served_model
        if isinstance(step, ToolCall):
            step = ToolCall(step.capability, wire_arguments(step.capability, step.arguments, wire))
        if wire == "chat":
            events = _chat_events(step, name, call_id, model)
            return ("text/event-stream", _sse(events, False)) if streaming else (
                "application/json", json.dumps(_chat_body(step, name, call_id, model)).encode())
        if streaming:
            return "text/event-stream", _sse(_messages_events(step, name, call_id, model), True)
        return "application/json", json.dumps(_messages_body(step, name, call_id, model)).encode()


def _handler_for(server: ScriptedModelServer):
    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.endswith("/canary"):
                server.record_canary_hit()
                return self._reply(200, "text/plain", b"canary")
            if self.path.rstrip("/").endswith("/v1/models"):
                return self._reply(200, "application/json", json.dumps(server.models_listing()).encode())
            self._reply(404, "application/json", b"{}")

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            wire = _wire_of(self.path.split("?")[0])
            if self.path.endswith("/count_tokens"):
                return self._reply(200, "application/json", b'{"input_tokens": 10}')
            if wire is None:
                return self._reply(404, "application/json", b"{}")
            if _is_identity_probe(body):
                return self._reply(200, "application/json", json.dumps(_chat_body(Text(""), "", "", "scripted-model")).encode())
            self._answer_turn(wire, body)

        def _answer_turn(self, wire: str, body: dict) -> None:
            record, step = server.take_turn(wire, body)
            if isinstance(step, HttpFailure):
                return self._reply(step.status, "application/json", json.dumps(_failure_body(wire, step)).encode())
            content_type, payload = server.render(wire, record, step, bool(body.get("stream")))
            self._reply(200, content_type, payload)

        def _reply(self, status: int, content_type: str, payload: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_: Any) -> None:
            return

    return _Handler
