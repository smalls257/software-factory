"""Provider.available_models carries a per-model context window, not a per-provider one.

Context window varies by model (measured: gemma-4-e4b=131072, qwen3.6-35b-a3b=262144),
so a single provider-level number under- or overstates every model but one. Widening
available_models from list[str] to a list of {id, context_window} objects lets each
model declare its own value. Existing DB rows may still be bare strings (pre-migration
or a deployment that hasn't migrated yet) — reads must tolerate that shape without
crashing, per the Silent Fallback guardrail: tolerate on read, never guess a number.
"""
from __future__ import annotations

from src.implementations.mappers import row_to_provider
from src.models import Provider, UpsertProviderRequest


def test_provider_accepts_bare_string_models_as_id_only():
    provider = Provider(
        id="local-llama",
        display_name="Local Llama",
        agent_provider="openai",
        available_models=["qwen/qwen3.6-35b-a3b"],
    )
    assert provider.available_models[0].id == "qwen/qwen3.6-35b-a3b"
    assert provider.available_models[0].context_window is None


def test_provider_accepts_model_objects_with_context_window():
    provider = Provider(
        id="local-llama",
        display_name="Local Llama",
        agent_provider="openai",
        available_models=[{"id": "qwen/qwen3.6-35b-a3b", "context_window": 262144}],
    )
    assert provider.available_models[0].context_window == 262144


def test_upsert_request_accepts_mixed_bare_strings_and_objects():
    body = UpsertProviderRequest(
        display_name="Local Llama",
        agent_provider="openai",
        available_models=[
            "google/gemma-4-e4b",
            {"id": "qwen/qwen3.6-35b-a3b", "context_window": 262144},
        ],
    )
    assert body.available_models[0].id == "google/gemma-4-e4b"
    assert body.available_models[0].context_window is None
    assert body.available_models[1].context_window == 262144


def test_row_to_provider_tolerates_legacy_string_array_from_db():
    # Simulates an unmigrated row: jsonb array of bare strings.
    row = {
        "id": "local-llama",
        "display_name": "Local Llama",
        "agent_provider": "openai",
        "base_url": None,
        "env_vars": "{}",
        "available_models": '["google/gemma-4-e4b", "qwen/qwen3.6-35b-a3b"]',
        "engines": "{}",
        "is_default": True,
        "is_active": True,
        "created_at": None,
        "updated_at": None,
    }
    provider = row_to_provider(row)
    assert [m.id for m in provider.available_models] == [
        "google/gemma-4-e4b",
        "qwen/qwen3.6-35b-a3b",
    ]
    assert all(m.context_window is None for m in provider.available_models)


def test_row_to_provider_reads_migrated_object_array_from_db():
    row = {
        "id": "local-llama",
        "display_name": "Local Llama",
        "agent_provider": "openai",
        "base_url": None,
        "env_vars": "{}",
        "available_models": '[{"id": "qwen/qwen3.6-35b-a3b", "context_window": 262144}]',
        "engines": "{}",
        "is_default": True,
        "is_active": True,
        "created_at": None,
        "updated_at": None,
    }
    provider = row_to_provider(row)
    assert provider.available_models[0].context_window == 262144
