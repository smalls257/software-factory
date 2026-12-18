"""State-contract truthfulness (round-2 finding #13).

_apply_patch used to drop unknown patch keys silently; execute_node used to
discard collected agent output; FactoryState.get used to return None for keys
that are not model fields with no signal. Each was a Silent Fallback that made
node-output bugs invisible. These tests pin the loud behaviour.
"""

from __future__ import annotations

import logging

from factory.state import FactoryState
from factory.pipeline.step_policy import _apply_patch


def test_apply_patch_warns_on_dropped_unknown_keys(caplog):
    state = FactoryState(task="t")
    with caplog.at_level(logging.WARNING):
        result = _apply_patch(state, {"pr_url": "http://x", "agent_output": "hi", "bogus": 1})
    # Known keys still applied.
    assert result.pr_url == "http://x"
    # The two non-model-field keys are named in a warning, not swallowed.
    warned = "\n".join(r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    assert "agent_output" in warned
    assert "bogus" in warned


def test_apply_patch_silent_when_all_keys_known(caplog):
    state = FactoryState(task="t")
    with caplog.at_level(logging.WARNING):
        _apply_patch(state, {"pr_url": "http://x", "gate_passed": True})
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]


def test_state_get_warns_on_non_model_field(caplog):
    """state.get('env') can never be set (score_pull_request_risk.py:178 phantom read).
    Reading a key absent from model_fields must emit a signal, not a silent None."""
    state = FactoryState(task="t")
    with caplog.at_level(logging.WARNING):
        value = state.get("env")
    assert value is None
    assert any("env" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


def test_state_get_silent_on_real_field(caplog):
    state = FactoryState(task="t", workspace="/w")
    with caplog.at_level(logging.WARNING):
        assert state.get("workspace") == "/w"
        assert state.get("container_id") is None  # real field, unset — no warning
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]
