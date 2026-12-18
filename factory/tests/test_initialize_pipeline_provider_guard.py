"""The coder-role provider guard sees only one fact — no provider env vars arrived.

It cannot distinguish 'role genuinely unconfigured' from 'orchestrator failed to
fetch the role config' (e.g. a context-service 5xx), so the message names both.
"""
import asyncio

import pytest

from factory.cycle_input import LoopCycleInput
from factory.pipeline_setup import NonRetryableCycleError, initialize_cycle_state


def _make_input(provider_env_vars):
    return LoopCycleInput(
        TaskId="00000000-0000-0000-0000-000000000001",
        RunId="00000000-0000-0000-0000-000000000002",
        PinId="00000000-0000-0000-0000-000000000003",
        ContentHash="abc",
        CycleNumber=0,
        Closure={"entry_node": "coder", "nodes": [], "edges": []},
        Repo="owner/repo",
        RepoUrl=None,
        Description="provider-guard",
        RedisUrl="redis://localhost:6379",
        ContextServiceUrl="http://does-not-matter",
        ProviderEnvVars=provider_env_vars,
    )


def test_missing_provider_env_vars_raises_non_retryable(monkeypatch):
    monkeypatch.setenv("LANGFUSE_HOST", "http://localhost:9999")

    with pytest.raises(NonRetryableCycleError):
        asyncio.run(initialize_cycle_state(_make_input({})))


def test_missing_provider_env_vars_message_names_both_causes(monkeypatch):
    monkeypatch.setenv("LANGFUSE_HOST", "http://localhost:9999")

    with pytest.raises(NonRetryableCycleError) as exc_info:
        asyncio.run(initialize_cycle_state(_make_input({})))

    message = str(exc_info.value)
    assert "context-service" in message.lower()
    assert "unconfigured" in message.lower() or "not configured" in message.lower()
