"""`factory setup-provider`: the registry row is repointed and the registry proves it can reach the server.

The client only ever PATCHes the URL keys; it never reads env_vars, so no secret
value (or ref) passes through the developer's shell.
"""
import json

import httpx
from click.testing import CliRunner

import factory_sdk.cli as cli
import factory_sdk.cli_provider as cli_provider


class _Registry:
    def __init__(self, patch_status=200, models_status=200):
        self.row = {"id": "prov-a", "is_default": True}
        self.statuses = {"patch": patch_status, "models": models_status}
        self.requests: list[tuple[str, str]] = []
        self.patch_body = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        if path == "/providers":
            return httpx.Response(200, json=[self.row])
        if path.endswith("/models"):
            return self._reply("models", ["m1", "m2"])
        if request.method == "PATCH":
            self.patch_body = json.loads(request.content)
            return self._reply("patch", self.patch_body)
        return httpx.Response(405, json={"detail": "unexpected request"})

    def _reply(self, step, ok_body):
        status = self.statuses[step]
        if status == 200:
            return httpx.Response(200, json=ok_body)
        return httpx.Response(status, json={"detail": f"{step} went wrong"})


def _invoke(monkeypatch, registry, *args):
    monkeypatch.setattr(cli, "open_client", lambda **kw: httpx.Client(
        base_url="http://cs", transport=httpx.MockTransport(registry)))
    return CliRunner().invoke(cli.main, ["setup-provider", *args])


def test_setup_provider_never_reads_env_vars(monkeypatch):
    registry = _Registry()

    result = _invoke(monkeypatch, registry, "http://192.168.1.50:8089/")

    assert result.exit_code == 0, result.output
    assert ("GET", "/providers/prov-a") not in registry.requests
    assert [r for r in registry.requests if r[0] in ("PUT", "PATCH")] == [("PATCH", "/providers/prov-a")]
    assert registry.patch_body == {
        "base_url": "http://192.168.1.50:8089",
        "env_vars": {"OPENAI_HOST": "http://192.168.1.50:8089",
                     "OPENAI_BASE_URL": "http://192.168.1.50:8089/v1"},
    }


def test_it_prints_the_models_the_registry_reached(monkeypatch):
    result = _invoke(monkeypatch, _Registry(), "http://host.docker.internal:8089")

    assert "m1" in result.output and "m2" in result.output
    assert "prov-a" in result.output


def test_a_missing_provider_fails_with_the_detail(monkeypatch):
    result = _invoke(monkeypatch, _Registry(patch_status=404), "http://10.0.0.2:8089", "--provider", "prov-a")

    assert result.exit_code == 1
    assert "prov-a" in result.output and "not in the registry" in result.output


def test_a_rejected_update_fails_with_the_server_detail(monkeypatch):
    result = _invoke(monkeypatch, _Registry(patch_status=500), "http://10.0.0.2:8089")

    assert result.exit_code == 1
    assert "500" in result.output and "patch went wrong" in result.output


def test_an_unreachable_model_server_fails_with_the_registry_detail(monkeypatch):
    result = _invoke(monkeypatch, _Registry(models_status=502), "http://10.0.0.2:8089")

    assert result.exit_code == 1
    assert "models went wrong" in result.output


def test_a_url_without_a_scheme_is_refused_before_any_write(monkeypatch):
    registry = _Registry()

    result = _invoke(monkeypatch, registry, "10.0.0.2:8089")

    assert result.exit_code == 1
    assert registry.patch_body is None


def _set_secret(monkeypatch, registry, *args):
    monkeypatch.setattr(cli_provider, "open_client", lambda **kw: httpx.Client(
        base_url="http://cs", transport=httpx.MockTransport(registry)))
    return CliRunner().invoke(cli.main, ["provider", "set-secret", *args])


def test_set_secret_patches_only_the_ref(monkeypatch):
    registry = _Registry()

    result = _set_secret(monkeypatch, registry, "hosted", "OPENAI_API_KEY", "model_api_key")

    assert result.exit_code == 0, result.output
    assert registry.requests == [("PATCH", "/providers/hosted")]
    assert registry.patch_body == {"env_vars": {"OPENAI_API_KEY": "secret://model_api_key"}}
    assert "model_api_key" in result.output


def test_set_secret_refuses_a_name_that_is_not_a_valid_reference(monkeypatch):
    registry = _Registry()

    result = _set_secret(monkeypatch, registry, "hosted", "OPENAI_API_KEY", "sk-live-abc!")

    assert result.exit_code != 0
    assert registry.requests == []
    assert "sk-live-abc" not in result.output


def test_set_secret_surfaces_the_registry_refusal(monkeypatch):
    result = _set_secret(monkeypatch, _Registry(patch_status=422), "hosted", "OPENAI_API_KEY", "model_api_key")

    assert result.exit_code == 1
    assert "422" in result.output and "patch went wrong" in result.output
