"""score_pull_request_risk's semantic layer must get a real provider env.

Production incident: a run reached gate -> PR -> reviewer cleanly, then died at
score_pull_request_risk with "OPENAI_API_KEY missing from agent env". The node read its env
from `state.get("env")`, which is not a FactoryState field at all — so it was
always {} and the semantic classifier ran with no provider credentials. Every
other agent-calling node assembles its env with build_role_env.
"""
from __future__ import annotations

import pytest

from factory.result import Ok

from factory.nodes import score_pull_request_risk as risk_module


@pytest.fixture(autouse=True)
def _agent_profile_lookup_stubbed(monkeypatch):
    """The role's provider profile is looked up over HTTP; a test must never reach the live service."""
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({"PI_MODEL": "m-local", "PI_PROVIDER": "compat_chat"}))


class _Policy:
    class semantic_review:
        enabled = True
        escalation_hints: list[str] = []


def test_semantic_layer_receives_the_provider_env(monkeypatch):
    captured: dict = {}

    def fake_run_role_with_schema(role, params, schema, **kwargs):
        captured["role"] = role
        captured["env"] = kwargs.get("env")
        raise risk_module.RoleOutputInvalid("pull_request_risk_scorer", 1, "stop here — env is the assertion")

    monkeypatch.setattr(risk_module, "run_role_with_schema", fake_run_role_with_schema)

    state = {
        "workspace": "/tmp/ws",
        "container_id": None,
        # The provider env the activity puts on state; build_role_env merges it.
        "provider_env": {
            "OPENAI_API_KEY": "local",
            "PI_MODEL": "some-model",
            "PI_PROVIDER": "local",
        },
    }

    risk_module._semantic_escalation_reason(_Policy, "diff --git a b", state)

    assert captured["env"], "score_pull_request_risk passed an empty env to the semantic classifier"
    assert captured["env"].get("OPENAI_API_KEY") == "local", (
        "provider credentials never reached the classifier — this is the "
        "production failure: OPENAI_API_KEY missing from agent env"
    )


def test_state_has_no_env_field_so_reading_it_is_always_empty():
    # Pins WHY the bug existed: `state.get("env")` looks plausible but no such
    # field is ever populated, so it silently yields {} rather than failing.
    from factory.state import FactoryState

    assert "env" not in FactoryState.__annotations__, (
        "a real `env` field would make state.get('env') legitimate; if one is "
        "added, revisit score_pull_request_risk's env assembly"
    )
