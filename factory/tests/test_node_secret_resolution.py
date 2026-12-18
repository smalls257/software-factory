"""Violation prevented: Leaky Narrative — pins and the registry carry names; the node's env carries values."""
import pytest

from factory.cycle_provider_env import NonRetryableCycleError
from factory.generic_agent_runner import _resolve_generic_env
from factory.nodes import _shared
from factory.result import Ok
from factory.secrets.chain import set_worker_secret_source
from factory.secrets.mapping_source import MappingSecretSource
from factory.tests._pinned_provider_stubs import LOCAL_PROVIDER, node_config

HOSTED = {**LOCAL_PROVIDER, "id": "hosted",
          "env_vars": {"PI_BASE_URL": "http://h/v1", "MODEL_API_KEY": "secret://model_api_key"}}


@pytest.fixture(autouse=True)
def worker_store(monkeypatch):
    set_worker_secret_source(MappingSecretSource({"model_api_key": "resolved-value", "ssh_deploy_key": "ssh-value"}, kind="env"))
    monkeypatch.setattr("factory.observability.agent_trace_env", lambda session_id=None: {})
    yield
    set_worker_secret_source(None)


def test_node_env_resolves_pinned_provider_ref():
    env, _ = _resolve_generic_env({"provider_env": {}}, node_config("n", HOSTED, "m-local"), "n")
    assert env["MODEL_API_KEY"] == "resolved-value"


def test_node_env_names_the_missing_secret():
    set_worker_secret_source(MappingSecretSource({}, kind="env"))
    with pytest.raises(NonRetryableCycleError, match="model_api_key"):
        _resolve_generic_env({"provider_env": {}}, node_config("n", HOSTED, "m-local"), "n")


def test_agent_declared_secret_reaches_only_that_nodes_env_as_upper_name():
    config = {**node_config("n", LOCAL_PROVIDER, "m-local"), "required_secrets": [{"name": "SSH_DEPLOY_KEY"}]}
    env, _ = _resolve_generic_env({"provider_env": {}}, config, "n")
    assert env["SSH_DEPLOY_KEY"] == "ssh-value"
    other, _ = _resolve_generic_env({"provider_env": {}}, node_config("o", LOCAL_PROVIDER, "m-local"), "o")
    assert "SSH_DEPLOY_KEY" not in other


def test_role_env_resolves_registry_ref(monkeypatch):
    monkeypatch.setattr(_shared, "agent_env_overrides", lambda role: Ok({"MODEL_API_KEY": "secret://model_api_key"}))
    env = _shared.build_role_env("coder", {"provider_env": {"PI_MODEL": "m"}})
    assert env["MODEL_API_KEY"] == "resolved-value"


def test_role_env_resolves_run_state_ref(monkeypatch):
    monkeypatch.setattr(_shared, "agent_env_overrides", lambda role: Ok({}))
    env = _shared.build_role_env("coder", {"provider_env": {"MODEL_API_KEY": "secret://model_api_key"}})
    assert env["MODEL_API_KEY"] == "resolved-value"


def test_scorer_resolves_the_role_engine_env(monkeypatch):
    from factory.nodes import score_pull_request_risk as scorer
    monkeypatch.setattr(_shared, "agent_env_overrides", lambda role: Ok({}))
    monkeypatch.setattr(scorer, "role_engine_env", lambda role, engine: Ok({"MODEL_API_KEY": "secret://model_api_key"}))
    env = scorer._risk_scorer_env({"provider_env": {"PI_MODEL": "m"}, "run_engine": "pi"})
    assert env["MODEL_API_KEY"] == "resolved-value"


def _closure_agent_declaring(name: str) -> dict:
    """Shaped like a published agent pin: the declaration lives under execution_environment."""
    return {"id": "n", "kind": "agent", "name": "n", "version": 1,
            "config": {"execution_environment": {"required_secrets": [{"name": name}]}}}


def test_agent_declared_secret_from_a_real_pin_reaches_the_node_env():
    from factory.composition.node_config import node_config_from_closure
    config = {**node_config("n", LOCAL_PROVIDER, "m-local"), "execution_environment": node_config_from_closure(_closure_agent_declaring("ssh_deploy_key"))["execution_environment"]}
    env, _ = _resolve_generic_env({"provider_env": {}}, config, "n")
    assert env["SSH_DEPLOY_KEY"] == "ssh-value"


def test_agent_declared_platform_secret_does_not_widen_the_repo_narrowed_token():
    from factory.composition.node_config import node_config_from_closure
    config = {**node_config("n", LOCAL_PROVIDER, "m-local"), "execution_environment": node_config_from_closure(_closure_agent_declaring("github_token"))["execution_environment"]}
    env, _ = _resolve_generic_env({"provider_env": {}}, config, "n")
    assert "GITHUB_TOKEN" not in env
