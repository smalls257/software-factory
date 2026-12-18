"""phase() DSL builder SP1 reshape."""
from __future__ import annotations

import pytest

from factory_sdk.dsl.phase import phase, gate


def test_phase_accepts_lifecycles_list_and_serializes_to_invocations():
    p = phase("develop", type="develop", lifecycles=["${dev_lifecycle}"],
              gate=gate.all_tasks_completed())
    payload = p.to_payload(order=1)
    assert payload["lifecycles"] == [{"ref": "${dev_lifecycle}"}]
    assert payload["pending_reason"] is None
    assert "agents" not in payload
    assert "lifecycle_ref" not in payload


def test_phase_accepts_pending_reason_for_gate_only_checkpoint():
    p = phase("intake", type="intake", lifecycles=[],
              gate=gate.all_tasks_completed(),
              pending_reason="sp2_canned_lifecycle")
    payload = p.to_payload(order=0)
    assert payload["lifecycles"] == []
    assert payload["pending_reason"] == "sp2_canned_lifecycle"


def test_phase_rejects_legacy_agents_kwarg():
    with pytest.raises(TypeError):
        phase("intake", type="intake", agents=["scoper"])  # type: ignore[call-arg]


def test_phase_rejects_legacy_lifecycle_kwarg():
    with pytest.raises(TypeError):
        phase("develop", type="develop", lifecycle="${dev_lifecycle}")  # type: ignore[call-arg]
