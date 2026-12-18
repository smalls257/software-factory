"""agent_env_overrides must resolve PI_CONTEXT_WINDOW per-MODEL, not per-provider.

Context window is a property of the model, not the provider: on the live box
qwen3.6-35b-a3b runs at 262144 while gemma-4-e4b runs at 131072, under the same
local-llama provider. A single provider.env_vars["PI_CONTEXT_WINDOW"] value can
only be correct for one of them (understating just costs headroom; overstating
makes PI compact too late and overflow). provider.available_models now carries
{id, context_window} per model — this must win over the provider-wide fallback,
which stays in place for models with no per-model entry (Silent Fallback guard:
never invent a number when the model isn't found).
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from factory.nodes._shared import agent_env_overrides


def _profile(model: str, available_models: list, provider_window: str | None = None) -> dict:
    env_vars = {"PI_CONTEXT_WINDOW": provider_window} if provider_window else {}
    return {
        "model": model,
        "provider": {
            "agent_provider": "compat_chat",
            "env_vars": env_vars,
            "available_models": available_models,
        },
    }


def _mock_response(payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = payload
    return resp


def test_per_model_context_window_wins_over_provider_fallback():
    profile = _profile(
        model="qwen/qwen3.6-35b-a3b",
        available_models=[
            {"id": "google/gemma-4-e4b", "context_window": 131072},
            {"id": "qwen/qwen3.6-35b-a3b", "context_window": 262144},
        ],
        provider_window="131072",
    )
    with patch("httpx.get", return_value=_mock_response(profile)):
        overrides = agent_env_overrides("coder").value
    assert overrides["PI_CONTEXT_WINDOW"] == "262144"


def test_provider_level_value_is_fallback_when_model_not_in_available_models():
    profile = _profile(
        model="unknown/model-x",
        available_models=[{"id": "google/gemma-4-e4b", "context_window": 131072}],
        provider_window="131072",
    )
    with patch("httpx.get", return_value=_mock_response(profile)):
        overrides = agent_env_overrides("coder").value
    assert overrides["PI_CONTEXT_WINDOW"] == "131072"


def test_no_context_window_set_when_neither_model_nor_provider_declare_one():
    profile = _profile(model="google/gemma-4-e4b", available_models=[])
    with patch("httpx.get", return_value=_mock_response(profile)):
        overrides = agent_env_overrides("coder").value
    assert "PI_CONTEXT_WINDOW" not in overrides


def test_tolerates_legacy_bare_string_available_models():
    # Pre-migration profile payload: available_models still bare id strings.
    profile = _profile(
        model="qwen/qwen3.6-35b-a3b",
        available_models=["google/gemma-4-e4b", "qwen/qwen3.6-35b-a3b"],
        provider_window="131072",
    )
    with patch("httpx.get", return_value=_mock_response(profile)):
        overrides = agent_env_overrides("coder").value
    # No context_window on the string-shaped entry — provider fallback still wins.
    assert overrides["PI_CONTEXT_WINDOW"] == "131072"


def test_falls_back_to_agent_definition_model_binding_when_profile_stripped():
    empty_profile = {"role": "coder", "display_name": "Coder", "timeout_seconds": 180}
    definition = {"name": "coder", "model_binding": {"provider_id": "local-srv", "model": "model-fast"}}
    provider = {
        "id": "local-srv",
        "agent_provider": "compat_chat",
        "env_vars": {"OPENAI_BASE_URL": "http://localhost:8081/v1", "OPENAI_API_KEY": "local", "PI_PROVIDER": "local"},
        "available_models": [{"id": "model-fast", "context_window": 262144}],
    }
    responses = [_mock_response(empty_profile), _mock_response(definition), _mock_response(provider)]
    with patch("httpx.get", side_effect=responses):
        overrides = agent_env_overrides("coder").value
    assert overrides["PI_MODEL"] == "model-fast"
    assert overrides["PI_PROVIDER"] == "local"
    assert overrides["OPENAI_BASE_URL"] == "http://localhost:8081/v1"
    assert overrides["PI_CONTEXT_WINDOW"] == "262144"
