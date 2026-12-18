import httpx
from click.testing import CliRunner

import factory_sdk.cli as cli
from factory_sdk.model_setup import ModelSetupError


def _invoke(monkeypatch, args, served=("prov-a", ["m1", "m2"], None), bound=("coder@4",), fail=None):
    calls = {}

    def fake_served(client, provider_id):
        if fail:
            raise ModelSetupError(fail)
        calls["provider_arg"] = provider_id
        return served

    def fake_bind(client, model, provider_id, served=None):
        calls["bind"] = (model, provider_id)
        return list(bound)

    monkeypatch.setattr(cli, "served_models_noted", fake_served)
    monkeypatch.setattr(cli, "activate_provider", lambda client, provider_id: calls.setdefault("activated", provider_id) and True)
    monkeypatch.setattr(cli, "bind_models", fake_bind)
    return CliRunner().invoke(cli.main, ["setup-model", *args]), calls


def test_without_a_model_it_lists_what_the_server_serves(monkeypatch):
    result, calls = _invoke(monkeypatch, [])

    assert result.exit_code == 0
    assert "m1" in result.output and "m2" in result.output
    assert "factory setup-model <model>" in result.output
    assert "bind" not in calls


def test_with_a_model_it_binds_and_reports_each_agent(monkeypatch):
    result, calls = _invoke(monkeypatch, ["m1"])

    assert result.exit_code == 0
    assert calls["bind"] == ("m1", "prov-a")
    assert "coder@4" in result.output


def test_provider_option_is_forwarded(monkeypatch):
    _, calls = _invoke(monkeypatch, ["m1", "--provider", "prov-b"])

    assert calls["provider_arg"] == "prov-b"


def test_a_setup_failure_exits_nonzero_with_its_message(monkeypatch):
    result, _ = _invoke(monkeypatch, ["m1"], fail="provider 'prov-a' is unreachable")

    assert result.exit_code == 1
    assert "provider 'prov-a' is unreachable" in result.output


def test_a_keyed_provider_says_its_models_come_from_the_stored_list(monkeypatch):
    result, _ = _invoke(monkeypatch, [], served=("claude-api", ["m1"], cli_note()))

    assert "keyed provider: using its listed models; the registry cannot call it" in result.output


def test_binding_activates_the_provider(monkeypatch):
    result, calls = _invoke(monkeypatch, ["m1"])

    assert calls["activated"] == "prov-a" and "activated provider 'prov-a'" in result.output


def cli_note():
    from factory_sdk.model_setup import KEYED_PROVIDER_NOTE
    return KEYED_PROVIDER_NOTE
