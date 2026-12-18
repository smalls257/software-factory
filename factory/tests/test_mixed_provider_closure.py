"""Violation prevented: Distributed Monolith. One run-wide env must not decide every node's engine."""
import pytest

from factory.agent_backend import should_use_cli_engine
from factory.cycle_provider_env import NonRetryableCycleError
from factory.generic_agent_runner import _resolve_generic_env
from factory.tests._pinned_provider_stubs import CLI_PROVIDER, LOCAL_PROVIDER, node_config

_LOCAL_RUN_ENV = {"PI_MODEL": "m-local", "PI_PROVIDER": "compat_chat", "OPENAI_API_KEY": "local-key"}


@pytest.fixture(autouse=True)
def _worker_env(monkeypatch):
    monkeypatch.delenv("FACTORY_AGENT_BACKEND", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "worker-ambient-key")
    monkeypatch.setattr("factory.observability.agent_trace_env", lambda session_id=None: {})


def _env_for(provider, model, run_env):
    state = {"provider_env": run_env}
    env, _ = _resolve_generic_env(state, node_config("n", provider, model), "n")
    return env


@pytest.mark.parametrize("first_is_cli", [False, True])
def test_each_node_runs_on_its_own_engine_whatever_the_run_env(first_is_cli):
    run_env = {} if first_is_cli else _LOCAL_RUN_ENV
    local = _env_for(LOCAL_PROVIDER, "m-local", run_env)
    cli = _env_for(CLI_PROVIDER, "m-cli", run_env)

    assert should_use_cli_engine(cli) is True
    assert should_use_cli_engine(local) is False


def test_cli_node_inherits_nothing_from_the_local_provider_or_worker():
    cli = _env_for(CLI_PROVIDER, "m-cli", _LOCAL_RUN_ENV)

    assert "OPENAI_API_KEY" not in cli
    assert "ANTHROPIC_API_KEY" not in cli
    assert cli["PI_MODEL"] == "m-cli"


def test_node_without_a_pinned_provider_is_non_retryable():
    with pytest.raises(NonRetryableCycleError, match="requeue"):
        _env_for(None, "m", _LOCAL_RUN_ENV)


def test_binding_record_names_the_pinned_provider_as_source():
    state = {"provider_env": _LOCAL_RUN_ENV}

    _, record = _resolve_generic_env(state, node_config("n", LOCAL_PROVIDER, "m-local"), "n")

    assert record["model_source"] == "pinned_provider"
    assert record["provider_source"] == "pinned_provider"
