"""Provider env must be run-scoped, never written to process-global os.environ."""

from __future__ import annotations

from factory.result import Ok
import os

import pytest

from factory.secrets.mapping_source import MappingSecretSource

from factory import pipeline_setup
from factory.cycle_input import LoopCycleInput
from factory.state import FactoryState, RunStatus


def _fake_build(args):
    return FactoryState(
        task="t", repo="o/r", workspace="/ws", branch="b", attempt=1,
        gate_passed=False, review_passed=False, error=None, review_findings=[],
        pr_url=None, trace_id=None, task_id=args.task_id, github_issue_number=None,
        status=RunStatus.RUNNING, total_duration_ms=0, start_ms=0,
    )


def _cycle_input(run_id: str, provider_key: str) -> LoopCycleInput:
    return LoopCycleInput(
        TaskId=f"t-{run_id}",
        RunId=run_id,
        PinId="p1",
        ContentHash="h1",
        CycleNumber=0,
        Closure={"entry_node": "coder", "nodes": [], "edges": []},
        Repo="o/r",
        Description="d",
        ProviderEnvVars={provider_key: f"key-{run_id}", "PI_BASE_URL": "http://x/v1"},
        Model=f"model-{run_id}",
    )


@pytest.mark.asyncio
async def test_initialize_cycle_carries_provider_env_in_state_not_os_environ(monkeypatch):
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(pipeline_setup, "build_initial_state", _fake_build)
    monkeypatch.setattr(pipeline_setup, "prepare_branch", lambda *a, **k: None)
    monkeypatch.setattr("factory.observability.get_client", lambda: None)

    state_a = await pipeline_setup.initialize_cycle_state(_cycle_input("A", "OPENAI_API_KEY"))
    state_b = await pipeline_setup.initialize_cycle_state(_cycle_input("B", "ANTHROPIC_API_KEY"))

    assert "OPENAI_API_KEY" not in os.environ
    assert "ANTHROPIC_API_KEY" not in os.environ
    assert state_a["provider_env"]["OPENAI_API_KEY"] == "key-A"
    assert state_a["provider_env"]["PI_MODEL"] == "model-A"
    assert "ANTHROPIC_API_KEY" not in state_a["provider_env"]
    assert state_b["provider_env"]["ANTHROPIC_API_KEY"] == "key-B"
    assert state_b["provider_env"]["PI_MODEL"] == "model-B"
    assert "OPENAI_API_KEY" not in state_b["provider_env"]


def test_build_role_env_prefers_run_state_over_process_env(monkeypatch):
    from factory.nodes import _shared

    monkeypatch.setenv("OPENAI_API_KEY", "FOREIGN-from-another-run")
    monkeypatch.setattr(_shared, "agent_env_overrides", lambda role: Ok({}))
    monkeypatch.setattr("factory.observability.agent_trace_env", lambda session_id=None: {})

    monkeypatch.setattr("factory.secrets.chain._worker_source", MappingSecretSource({"mine": "MINE"}, kind="env"))
    state = {"provider_env": {"OPENAI_API_KEY": "secret://mine", "PI_MODEL": "m", "PI_PROVIDER": "compat_chat"}}
    env = _shared.build_role_env("coder", state)

    assert env["OPENAI_API_KEY"] == "MINE"
    assert env["PI_MODEL"] == "m"


PINNED_PROVIDER = {
    "id": "local-llama", "display_name": "Local", "agent_provider": "local", "base_url": None,
    "env_vars": {"OPENAI_BASE_URL": "http://model-host.example:8081/v1"}, "available_models": [],
    "engines": {"pi": {"env_vars": {}, "provider_family": "local"}},
}


def test_discover_provider_env_uses_pinned_closure_model_binding(monkeypatch):
    from factory import cycle_provider_env

    inp = LoopCycleInput(
        TaskId="t-pin",
        RunId="r-pin",
        PinId="p-pin",
        ContentHash="h-pin",
        CycleNumber=0,
        Closure={
            "entry_node": "coder",
            "nodes": [{"id": "coder", "kind": "agent", "name": "coder", "config": {"model_binding": {"provider_id": "local-llama", "model": "model-pinned"}, "resolved_provider": PINNED_PROVIDER, "resolved_engine": {"name": "pi"}}}],
            "edges": [],
        },
        Repo="o/r",
        Description="d",
    )
    discovered = cycle_provider_env.discover_provider_env(inp)
    assert discovered["PI_MODEL"] == "model-pinned"
    assert discovered["OPENAI_BASE_URL"] == "http://model-host.example:8081/v1"
