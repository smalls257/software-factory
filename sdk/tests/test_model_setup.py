"""`factory setup-model`: pick a model the provider's server really serves, then
fill it into every registered agent version that declares none."""
import json

import httpx
import pytest

from factory_sdk.model_setup import ModelSetupError, activate_provider, bind_models, served_models, served_models_noted


def _agent_row(name, version, model=None):
    return {"name": name, "version": version, "namespace": "local",
            "model_binding": {"model": model} if model else None}


class _Registry:
    def __init__(self, providers=None, models=None, agents=None, model_status=200):
        self.providers = providers if providers is not None else [
            {"id": "prov-a", "is_default": True}, {"id": "prov-b", "is_default": False}]
        self.models, self.agents, self.model_status = models or [], agents or [], model_status
        self.puts = []
        self.provider_record = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/providers":
            return httpx.Response(200, json=self.providers)
        if path.endswith("/models"):
            return self._models_reply(path)
        if path.startswith("/providers/") and request.method == "GET":
            return httpx.Response(200, json=self.provider_record)
        if path == "/agent-definitions":
            return httpx.Response(200, json=self.agents)
        self.puts.append((path, json.loads(request.content)))
        return httpx.Response(200, json={})

    def _models_reply(self, path):
        self.models_path = path
        if path.split("/")[2] not in {p["id"] for p in self.providers}:
            return httpx.Response(404, json={"detail": "Provider not found"})
        if self.model_status != 200:
            return httpx.Response(self.model_status, json={"detail": "Failed to reach provider: refused"})
        return httpx.Response(200, json=self.models)

    def client(self):
        return httpx.Client(base_url="http://cs", transport=httpx.MockTransport(self))


def test_served_models_uses_the_default_provider_when_none_is_named():
    registry = _Registry(models=["m1", "m2"])

    provider_id, models = served_models(registry.client(), None)

    assert (provider_id, models) == ("prov-a", ["m1", "m2"])
    assert registry.models_path == "/providers/prov-a/models"


def test_served_models_names_an_unreachable_provider():
    with pytest.raises(ModelSetupError, match="prov-a.*refused"):
        served_models(_Registry(model_status=502).client(), None)


def test_served_models_fails_when_the_server_serves_nothing():
    with pytest.raises(ModelSetupError, match="serves no models"):
        served_models(_Registry(models=[]).client(), None)


def test_unknown_provider_is_named():
    with pytest.raises(ModelSetupError, match="nope"):
        served_models(_Registry(models=["m"]).client(), "nope")


def test_no_default_provider_fails_loudly():
    registry = _Registry(providers=[{"id": "x", "is_default": False}], models=["m"])

    with pytest.raises(ModelSetupError, match="no default provider"):
        served_models(registry.client(), None)


def test_bind_models_binds_every_unbound_version_and_leaves_bound_ones():
    registry = _Registry(agents=[_agent_row("coder", 4), _agent_row("coder", 3),
                                 _agent_row("tester", 4, model="keep")])

    bound = bind_models(registry.client(), "m1", "prov-a")

    assert bound == ["coder@4", "coder@3"]
    assert registry.puts == [
        ("/agent-definitions/coder/versions/4/model-binding", {"model": "m1", "provider_id": "prov-a"}),
        ("/agent-definitions/coder/versions/3/model-binding", {"model": "m1", "provider_id": "prov-a"})]


def test_bind_refuses_a_model_the_server_does_not_serve():
    registry = _Registry(models=["m1"], agents=[_agent_row("coder", 4)])

    with pytest.raises(ModelSetupError, match="'ghost'.*m1"):
        bind_models(registry.client(), "ghost", "prov-a", served=["m1"])

    assert registry.puts == []


def test_a_rejected_bind_stops_loudly():
    def handler(request):
        if request.method == "PUT":
            return httpx.Response(409, json={"detail": "already declares model"})
        return httpx.Response(200, json=[_agent_row("coder", 4)])

    client = httpx.Client(base_url="http://cs", transport=httpx.MockTransport(handler))

    with pytest.raises(ModelSetupError, match="coder@4.*409"):
        bind_models(client, "m1", "prov-a")


def _keyed(available, is_active=True):
    registry = _Registry(model_status=409)
    registry.provider_record = {"id": "prov-a", "available_models": available, "is_active": is_active,
                                "secret_refs": [{"env_key": "K", "name": "model_api_key"}]}
    return registry


def test_a_keyed_provider_falls_back_to_its_listed_models_and_says_so():
    registry = _keyed([{"id": "claude-sonnet-5-5", "context_window": 200000}, "bare-id"])

    provider_id, models, note = served_models_noted(registry.client(), None)

    assert (provider_id, models) == ("prov-a", ["claude-sonnet-5-5", "bare-id"])
    assert "keyed provider: using its listed models; the registry cannot call it" == note


def test_a_keyed_provider_with_no_listed_models_fails_with_the_reason():
    with pytest.raises(ModelSetupError, match="needs a worker secret.*lists none"):
        served_models(_keyed([]).client(), None)


def test_activate_provider_patches_only_an_inactive_one():
    inactive, active = _keyed(["m"], is_active=False), _keyed(["m"])

    assert activate_provider(inactive.client(), "prov-a") is True
    assert activate_provider(active.client(), "prov-a") is False
