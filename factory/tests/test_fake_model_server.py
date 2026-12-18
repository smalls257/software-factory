"""Unit tests for the fake model HTTP server.

These are pure network tests — no PI subprocess, no fixtures, just the server.
"""

from __future__ import annotations

import json

import httpx
import pytest

from factory.tests.fake_model.server import (
    ScriptedResponseServer,
    text_response,
    tool_call_response,
)


@pytest.fixture
def server():
    s = ScriptedResponseServer()
    s.start()
    yield s
    s.stop()


def _completions_url(server: ScriptedResponseServer) -> str:
    # base_url is already "http://host:port/v1" — just append the path segment.
    return server.base_url + "/chat/completions"


# ── Non-streaming ─────────────────────────────────────────────────────────────

def test_text_response_non_streaming(server):
    server.set_responses([text_response("Hello from fake model")])

    resp = httpx.post(_completions_url(server), json={
        "model": "fake-model",
        "messages": [{"role": "user", "content": "hi"}],
    })

    assert resp.status_code == 200
    body = resp.json()
    assert body["choices"][0]["message"]["content"] == "Hello from fake model"
    assert body["choices"][0]["finish_reason"] == "stop"


def test_tool_call_response_non_streaming(server):
    server.set_responses([tool_call_response("submit_review", {"verdict": "approve"})])

    resp = httpx.post(_completions_url(server), json={
        "model": "fake-model",
        "messages": [{"role": "user", "content": "review this"}],
    })

    assert resp.status_code == 200
    body = resp.json()
    choice = body["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    tool = choice["message"]["tool_calls"][0]
    assert tool["function"]["name"] == "submit_review"
    assert json.loads(tool["function"]["arguments"]) == {"verdict": "approve"}


# ── Streaming ─────────────────────────────────────────────────────────────────

def test_text_response_streaming(server):
    server.set_responses([text_response("Streamed content")])

    resp = httpx.post(_completions_url(server), json={
        "model": "fake-model",
        "messages": [{"role": "user", "content": "hi"}],
        "stream": True,
    })

    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]

    chunks = _parse_sse(resp.text)
    content = "".join(
        c["choices"][0]["delta"].get("content", "")
        for c in chunks if c != "[DONE]"
    )
    assert "Streamed content" in content


def test_tool_call_response_streaming(server):
    server.set_responses([tool_call_response("my_tool", {"arg": "val"})])

    resp = httpx.post(_completions_url(server), json={
        "model": "fake-model",
        "messages": [{"role": "user", "content": "call it"}],
        "stream": True,
    })

    chunks = [c for c in _parse_sse(resp.text) if c != "[DONE]"]
    finish_reasons = [c["choices"][0].get("finish_reason") for c in chunks]
    assert "tool_calls" in finish_reasons


# ── Script sequencing ─────────────────────────────────────────────────────────

def test_responses_advance_in_order(server):
    server.set_responses([text_response("first"), text_response("second")])

    first = _call(server)
    second = _call(server)

    assert first == "first"
    assert second == "second"


def test_last_response_repeats_when_exhausted(server):
    server.set_responses([text_response("only")])

    assert _call(server) == "only"
    assert _call(server) == "only"  # repeats
    assert _call(server) == "only"


def test_set_responses_resets_index(server):
    server.set_responses([text_response("a"), text_response("b")])
    _call(server)  # advance to b

    server.set_responses([text_response("reset")])
    assert _call(server) == "reset"


# ── Attempt-boundary heuristic (tracker #64) ────────────────────────────────
#
# role_runner retries a role by launching a brand-new PI subprocess. Every
# attempt's *first* request carries the same message_count (system + task
# only); a continuing turn within one attempt's own conversation always
# carries MORE messages, since its history accumulates. next_response()
# uses that to tell "a new attempt started" (message_count <= the first
# message_count ever seen) apart from "the same attempt is asking again"
# (message_count grew past that baseline). These tests call next_response()
# directly rather than through the HTTP fixture, since message_count is the
# thing under test and the transport layer is incidental to it.

def test_new_attempt_advances_to_next_script_item():
    server = ScriptedResponseServer()
    server.set_responses([text_response("attempt-1 opening"), text_response("attempt-2 opening")])

    first_attempt = server.next_response(message_count=6)
    second_attempt = server.next_response(message_count=6)  # fresh subprocess, same baseline

    assert first_attempt["content"] == "attempt-1 opening"
    assert second_attempt["content"] == "attempt-2 opening"


def test_continuing_turn_replays_current_item_without_advancing():
    server = ScriptedResponseServer()
    server.set_responses([text_response("only item"), text_response("never reached")])

    opening = server.next_response(message_count=6)
    continued_turn = server.next_response(message_count=9)  # same attempt, history grew

    assert opening["content"] == "only item"
    assert continued_turn["content"] == "only item"


def test_trailing_tool_call_served_once_then_synthetic_stop():
    """Pins tracker #64. PI's extension ctx.shutdown() can't interrupt an
    in-flight turn loop, so after a terminal tool_call PI still asks the
    fake model for one more turn before shutdown lands. Re-serving the same
    tool_call there made PI re-invoke it forever, turn-storming past the
    50-turn budget. The fix serves a synthetic stop reply for that extra
    turn instead — this test fails if that de-duplication regresses.
    """
    server = ScriptedResponseServer()
    server.set_responses([tool_call_response("submit_review", {"verdict": "approve"})])

    served = server.next_response(message_count=6)
    extra_turn_1 = server.next_response(message_count=9)
    extra_turn_2 = server.next_response(message_count=12)

    assert served["type"] == "tool_call"
    assert extra_turn_1 == text_response("Done.")
    assert extra_turn_2 == text_response("Done.")


def test_tool_call_dedup_resets_per_attempt():
    server = ScriptedResponseServer()
    server.set_responses([
        tool_call_response("submit_review", {"verdict": "approve"}),
        tool_call_response("submit_review", {"verdict": "reject"}),
    ])

    attempt_1_terminal = server.next_response(message_count=6)
    attempt_1_extra_turn = server.next_response(message_count=9)
    attempt_2_terminal = server.next_response(message_count=6)  # new subprocess

    assert attempt_1_terminal["arguments"] == {"verdict": "approve"}
    assert attempt_1_extra_turn == text_response("Done.")
    assert attempt_2_terminal["type"] == "tool_call"
    assert attempt_2_terminal["arguments"] == {"verdict": "reject"}


def test_script_exhaustion_clamps_to_last_item_across_attempts():
    server = ScriptedResponseServer()
    server.set_responses([text_response("only")])

    server.next_response(message_count=6)          # attempt 1 consumes the only item
    second = server.next_response(message_count=6)  # attempt 2: would-be index clamps to last
    third = server.next_response(message_count=6)   # attempt 3: same clamp

    assert second["content"] == "only"
    assert third["content"] == "only"


# ── Models endpoint ───────────────────────────────────────────────────────────

def test_models_endpoint(server):
    resp = httpx.get(server.base_url + "/models")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert any(m["id"] == "fake-model" for m in data)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _call(server: ScriptedResponseServer) -> str:
    resp = httpx.post(_completions_url(server), json={
        "model": "fake-model",
        "messages": [{"role": "user", "content": "test"}],
    })
    return resp.json()["choices"][0]["message"]["content"]


def _parse_sse(text: str) -> list:
    results = []
    for line in text.splitlines():
        if line.startswith("data: "):
            payload = line[6:]
            if payload == "[DONE]":
                results.append("[DONE]")
            else:
                results.append(json.loads(payload))
    return results
