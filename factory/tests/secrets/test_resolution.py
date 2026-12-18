"""Resolving secret:// refs on the worker. Violation prevented: Leaky Narrative — values never named in errors."""
from factory.result import Err, Ok
from factory.secrets.mapping_source import MappingSecretSource
from factory.secrets.resolution import resolve_env

SOURCE = MappingSecretSource({"model_api_key": "real-value"}, kind="env")


def test_a_ref_becomes_its_value():
    env = {"MODEL_API_KEY": "secret://model_api_key", "PI_MODEL": "m"}
    assert resolve_env(env, SOURCE, "provider:hosted") == Ok({"MODEL_API_KEY": "real-value", "PI_MODEL": "m"})


def test_keyless_placeholder_passes_through():
    assert resolve_env({"MODEL_API_KEY": "local"}, SOURCE, "provider:local") == Ok({"MODEL_API_KEY": "local"})


def test_a_missing_ref_names_the_secret_and_the_owner():
    result = resolve_env({"MODEL_API_KEY": "secret://absent"}, SOURCE, "provider:hosted")
    assert isinstance(result, Err) and "absent" in result.error and "provider:hosted" in result.error


def test_a_literal_on_a_secret_shaped_key_names_owner_and_key_never_the_value(caplog):
    result = resolve_env({"MODEL_API_KEY": "sk-literal-value-123"}, SOURCE, "provider:hosted")
    assert isinstance(result, Err)
    assert "provider:hosted" in result.error and "MODEL_API_KEY" in result.error
    assert "sk-literal-value-123" not in result.error + caplog.text


def test_a_malformed_ref_is_an_err_not_an_exception():
    assert isinstance(resolve_env({"K": "secret://1bad"}, SOURCE, "provider:x"), Err)


def test_github_token_resolves_from_the_github_identity(monkeypatch):
    monkeypatch.setattr("factory.secrets.resolution._platform_token", lambda: "gh-value")
    assert resolve_env({"GH": "secret://github_token"}, SOURCE, "action:pr") == Ok({"GH": "gh-value"})
