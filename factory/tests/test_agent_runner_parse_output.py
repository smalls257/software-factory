"""Unit tests for factory.agents.agent_runner.parse_agent_output.

Tracker #76: this parsing function used to manufacture a synthetic success
payload whenever PI produced no assistant text, silently hiding exactly the
kind of failure the ticket exists to categorize. raise_on_empty lets a
caller with no human observer (dispatch_agent.py) opt into an honest failure
instead. The default (off) preserves the conversational CLI's existing
forgiving behavior — see agent_runner.main().
"""

from __future__ import annotations

import json

import pytest

from factory.agents.agent_runner import AgentProducedNoOutput, parse_agent_output


def _text_delta_event(text: str) -> str:
    return json.dumps({
        "type": "message_update",
        "assistantMessageEvent": {"type": "text_delta", "delta": text},
    })


class TestParseAgentOutputDefaultBehavior:
    def test_returns_assistant_text_when_present(self):
        jsonl = _text_delta_event("hello world")
        result = parse_agent_output(jsonl)
        assert result == {"response": "hello world"}

    def test_manufactures_placeholder_success_on_empty_output(self):
        # Documents existing behavior for the conversational CLI path — must
        # not change, since main() relies on it to keep a conversation going.
        result = parse_agent_output("")
        assert result["response"] == "Agent completed but returned no structured response."


class TestParseAgentOutputRaiseOnEmpty:
    def test_raises_agent_produced_no_output_when_text_is_empty(self):
        with pytest.raises(AgentProducedNoOutput):
            parse_agent_output("", raise_on_empty=True)

    def test_raises_when_jsonl_has_no_text_delta_events(self):
        jsonl = json.dumps({"type": "tool_execution_end", "isError": False})
        with pytest.raises(AgentProducedNoOutput):
            parse_agent_output(jsonl, raise_on_empty=True)

    def test_does_not_raise_when_text_present(self):
        jsonl = _text_delta_event("Found 2 issues")
        result = parse_agent_output(jsonl, raise_on_empty=True)
        assert result == {"response": "Found 2 issues"}
