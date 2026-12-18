"""Fake chat-completions-compatible model server for tests.

Speaks the /v1/chat/completions endpoint so PI can point its custom provider
at it without knowing the difference from a real LLM. Returns scripted
responses in order. Once exhausted: a trailing text response repeats
(harmless — PI's loop ends on the first one, so a repeat is never actually
requested); a trailing tool_call response does NOT repeat — it is followed by
a synthetic stop/text reply, since PI's extension shutdown() can't interrupt
an in-flight turn loop (see ScriptedResponseServer.next_response).

Supports both streaming (SSE) and non-streaming responses, and tool-call
responses (for Phase 3 extension tests).

Usage::

    server = ScriptedResponseServer()
    server.start()
    server.set_responses([
        {"type": "text", "content": '{"findings": []}'},
    ])
    # ... run PI against server.base_url/v1 ...
    server.stop()
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


# ── Response helpers ──────────────────────────────────────────────────────────

def text_response(content: str) -> dict:
    """Scripted response: assistant emits plain text."""
    return {"type": "text", "content": content}


def tool_call_response(name: str, arguments: dict) -> dict:
    """Scripted response: assistant calls a tool with given arguments."""
    return {"type": "tool_call", "name": name, "arguments": arguments}


# ── Chat-completions response serialisation ─────────────────────────────────────────────

def _to_completion(response: dict, served_model: str = "fake-model") -> dict:
    """Serialise a scripted response. `served_model` names the model id the
    body reports — independent of whatever id the request asked for, which
    is exactly the real host behaviour tracker #77/#85 probe against: the
    host holds one resident model and reports ITS identity, not the
    requested one."""
    if response["type"] == "text":
        return {
            "id": "fake-completion",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": served_model,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": response["content"]},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        }
    # tool_call
    return {
        "id": "fake-completion",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": served_model,
        "choices": [{
            "index": 0,
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_fake",
                    "type": "function",
                    "function": {
                        "name": response["name"],
                        "arguments": json.dumps(response["arguments"]),
                    },
                }],
            },
            "finish_reason": "tool_calls",
        }],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
    }


def _to_streaming_chunks(response: dict, served_model: str = "fake-model") -> list[dict]:
    base = {"id": "fake", "object": "chat.completion.chunk", "model": served_model}
    # Real chat-completions-compatible backends (llama.cpp, vLLM, LM Studio) attach
    # `usage` to the terminal chunk even when the client never asked for
    # stream_options.include_usage — _pi_config.py's models.json declares
    # supportsUsageInStreaming: False precisely because some local hosts
    # error on that request param, not because usage never arrives. A fake
    # server whose terminal chunk omits usage entirely is un-real-shaped: it
    # would make every scripted completion look like the zero-token guard's
    # failure case regardless of whether the run actually succeeded.
    usage = {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}

    if response["type"] == "text":
        return [
            {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {"content": response["content"]}, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": usage},
        ]

    # tool_call
    args_str = json.dumps(response["arguments"])
    return [
        {**base, "choices": [{"index": 0, "delta": {
            "role": "assistant", "content": None,
            "tool_calls": [{"index": 0, "id": "call_fake", "type": "function",
                            "function": {"name": response["name"], "arguments": ""}}],
        }, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {
            "tool_calls": [{"index": 0, "function": {"arguments": args_str}}],
        }, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}], "usage": usage},
    ]


# ── Model identity preflight probe ─────────────────────────────────────────────

def _is_model_identity_probe(body: dict) -> bool:
    """True iff `body` is `assert_model_identity`'s preflight probe, not a
    real PI conversation turn.

    Matched against the *exact* literal request `_probe_served_model_id`
    sends (factory/agents/backends/_pi_identity.py): a single `{"role": "user",
    "content": "ping"}` message, `max_tokens: 1`, and no `tools` key. PI's
    real first turn can never produce this shape — it always carries a
    system prompt plus the rendered task (never the literal string "ping"),
    is never capped at a 1-token completion, and (for every scripted role
    in this fixture) always declares tool definitions. Requiring all three
    signals together, rather than any one alone, is what makes the check
    safe: a real turn might coincidentally match one signal (e.g. a task
    prompt that happens to be short) but not all three at once.
    """
    messages = body.get("messages", [])
    return (
        messages == [{"role": "user", "content": "ping"}]
        and body.get("max_tokens") == 1
        and "tools" not in body
    )


# ── HTTP handler ──────────────────────────────────────────────────────────────

def _make_handler(srv: "ScriptedResponseServer"):
    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if "/v1/models" in self.path:
                body = json.dumps({
                    "object": "list",
                    "data": [{"id": "fake-model", "object": "model"}],
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            if "chat/completions" not in self.path:
                self.send_response(404)
                self.end_headers()
                return

            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length)) if length else {}

            if _is_model_identity_probe(body):
                # assert_model_identity only reads the response body's `model`
                # field (factory/agents/backends/_pi_identity.py:_probe_served_model_id)
                # — it never touches the scripted conversation. Answering it
                # here, before srv.next_response() is ever called, keeps the
                # probe from being counted as a turn: real hosts don't reserve
                # a slot in their own answer queue for a client's preflight
                # check either.
                self._send_json(text_response(""))
                return

            response = srv.next_response(message_count=len(body.get("messages", [])))

            if body.get("stream", False):
                self._send_streaming(response)
            else:
                self._send_json(response)

        def _send_json(self, response: dict) -> None:
            body = json.dumps(_to_completion(response, srv.served_model_id)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_streaming(self, response: dict) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in _to_streaming_chunks(response, srv.served_model_id):
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

        def log_message(self, fmt: str, *args: Any) -> None:  # suppress access log
            pass

    return _Handler


# ── Public API ────────────────────────────────────────────────────────────────

class ScriptedResponseServer:
    """Fake chat-completions-compatible server that returns scripted responses in sequence."""

    def __init__(self) -> None:
        self._responses: list[dict] = []
        self._script_pos: int = 0
        self._served_terminal_this_attempt: bool = False
        self._first_attempt_message_count: int | None = None
        # Real hosts report the identity of whatever model actually served
        # the request, independent of the id in the request — tracker #77's
        # proof was a nonexistent requested id still getting served by this
        # fixed resident identity. Defaults to "fake-model" to match every
        # response body's `model` field before this attribute existed.
        self.served_model_id: str = "fake-model"
        self._lock = threading.Lock()
        self._server: HTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url: str = ""

    def set_responses(self, responses: list[dict | str]) -> None:
        """Set the script; resets per-attempt tracking to start from item 0."""
        with self._lock:
            self._responses = [
                r if isinstance(r, dict) else text_response(r)
                for r in responses
            ]
            self._script_pos = 0
            self._served_terminal_this_attempt = False
            self._first_attempt_message_count = None

    def next_response(self, *, message_count: int = 0) -> dict:
        """Return the next scripted response for the calling PI attempt.

        role_runner retries a role by launching a brand-new PI subprocess —
        a fresh conversation, whose first request always carries the same
        (system + task) message count as every other attempt's first
        request. A continuing turn within one attempt's own conversation
        always carries MORE messages (its own history accumulates). That
        message-count signal is how this server tells "a new attempt has
        started, advance to the next script item" apart from "the same
        attempt is asking again, don't advance."

        The "asking again" case matters because PI's extension
        `ctx.shutdown()` only takes effect between RPC commands — checked
        once the whole prompt-processing loop returns (see pi's
        rpc-mode.js `checkShutdownRequested`) — not mid-loop. So after the
        model calls a terminal tool once, PI still asks the (fake) model for
        another turn before shutdown is honoured. Re-serving the same
        tool_call there would make PI re-invoke it — a scripted-fixture
        artifact (tracker #64), not something a real model does once it has
        already acknowledged a terminal action. This method instead serves a
        synthetic stop/text reply for that extra turn, so PI's loop
        terminates the way it would against a real, well-behaved model —
        without stealing the next attempt's own script item.
        """
        with self._lock:
            if not self._responses:
                return text_response("Done.")
            is_new_attempt = (
                self._first_attempt_message_count is None
                or message_count <= self._first_attempt_message_count
            )
            if self._first_attempt_message_count is None:
                self._first_attempt_message_count = message_count
            elif is_new_attempt:
                self._script_pos += 1
                self._served_terminal_this_attempt = False

            idx = min(self._script_pos, len(self._responses) - 1)
            resp = self._responses[idx]
            if resp["type"] == "tool_call":
                if self._served_terminal_this_attempt:
                    return text_response("Done.")
                self._served_terminal_this_attempt = True
            return resp

    def start(self) -> None:
        http_server = HTTPServer(("127.0.0.1", 0), _make_handler(self))
        port = http_server.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}/v1"
        self._server = http_server
        self._thread = threading.Thread(target=http_server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        # shutdown() only halts the serve loop; the listening socket stays bound,
        # so the OS keeps accepting connections into the backlog that nothing will
        # ever answer. Tests that stop a server to simulate a dead provider then
        # got a connect-success/read-hang instead of a refusal — the opposite of
        # what they assert. server_close() releases the socket so the port is
        # genuinely gone.
        if self._server:
            self._server.shutdown()
            self._server.server_close()
        if self._thread:
            self._thread.join(timeout=5)
