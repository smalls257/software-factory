"""Pre-flight. Violation prevented: Black Box — a run missing a secret must say so before any sandbox exists."""
import pytest

from factory.cycle_provider_env import NonRetryableCycleError
from factory.secrets import preflight
from factory.secrets.mapping_source import MappingSecretSource
from factory.secrets.preflight import MissingWorkerSecrets, require_run_secrets

CLOSURE = {"nodes": [{"config": {"resolved_provider": {"env_vars": {"MODEL_API_KEY": "secret://model_api_key"}}}}],
           "required_secrets": [{"name": "SSH_DEPLOY_KEY"}, {"name": "github_token"}]}


@pytest.fixture(autouse=True)
def no_github_identity(monkeypatch):
    monkeypatch.setattr(preflight, "github_identity_configured", lambda: False)


def test_missing_secrets_raise_the_contract_line():
    with pytest.raises(MissingWorkerSecrets) as caught:
        require_run_secrets(CLOSURE, MappingSecretSource({}, kind="env"), "factory-worker-1")
    assert isinstance(caught.value, NonRetryableCycleError)
    assert str(caught.value) == (
        "run needs secret(s) github_token, model_api_key, ssh_deploy_key, which worker factory-worker-1 "
        "does not have; add GITHUB_TOKEN=… to the worker secrets file (FACTORY_SECRETS_FILE) or "
        "FACTORY_SECRET_GITHUB_TOKEN to its env, then restart the worker")


def test_github_token_counts_as_held_when_the_identity_is_configured(monkeypatch):
    monkeypatch.setattr(preflight, "github_identity_configured", lambda: True)
    held = MappingSecretSource({"model_api_key": "v", "ssh_deploy_key": "v"}, kind="env")
    require_run_secrets(CLOSURE, held, "w")


def test_a_closure_naming_nothing_passes():
    require_run_secrets({"nodes": []}, MappingSecretSource({}, kind="env"), "w")
