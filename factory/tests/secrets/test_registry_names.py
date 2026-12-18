"""Violation prevented: Black Box — a secret only the registry names must fail pre-flight, not mid-run."""
import pytest

from factory.cycle_provider_env import NonRetryableCycleError
from factory.result import Err, Ok
from factory.secrets import preflight
from factory.secrets.mapping_source import MappingSecretSource
from factory.secrets.registry_names import registry_roles_in, registry_secret_names

CLOSURE = {"nodes": [{"kind": "action", "name": "score_pull_request_risk"}]}
PROVIDER = {"id": "hosted", "env_vars": {"MODEL_API_KEY": "secret://scorer_api_key"}}


def _fetch(path):
    return Ok({"provider": PROVIDER} if path.endswith("/model-binding") else None)


@pytest.fixture(autouse=True)
def no_github_identity(monkeypatch):
    monkeypatch.setattr(preflight, "github_identity_configured", lambda: False)


def test_the_risk_node_brings_its_registry_role():
    assert registry_roles_in({"nodes": [{"closure": CLOSURE}]}) == {"pull_request_risk_scorer"}
    assert registry_roles_in({"nodes": []}) == frozenset()


def test_names_come_from_the_roles_registry_provider():
    assert registry_secret_names(frozenset({"pull_request_risk_scorer"}), _fetch) == Ok(frozenset({"scorer_api_key"}))


def test_a_failed_lookup_is_an_err_not_an_empty_set():
    assert isinstance(registry_secret_names(frozenset({"r"}), lambda _p: Err("down")), Err)


def test_preflight_names_a_registry_only_secret_the_worker_lacks():
    names = registry_secret_names(frozenset({"pull_request_risk_scorer"}), _fetch).value
    with pytest.raises(preflight.MissingWorkerSecrets, match="scorer_api_key"):
        preflight.require_run_secrets(CLOSURE, MappingSecretSource({}, kind="env"), "w", names)


def test_an_unreachable_registry_stops_the_run_before_a_sandbox(monkeypatch):
    monkeypatch.setattr("factory.provider_binding._get_json", lambda _p: Err("down"))
    with pytest.raises(NonRetryableCycleError, match="down"):
        preflight.require_secrets_held_by_this_worker(CLOSURE)
