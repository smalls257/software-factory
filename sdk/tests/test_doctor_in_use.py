"""Doctor judges only what a run would actually use: a hosted-only install must not FAIL on local-model or starter-deploy gaps."""
from factory_sdk import dev
from factory_sdk.doctor_llm_provider import probe_llm_provider
from factory_sdk.doctor_worker_secrets import probe_worker_secrets
from factory_sdk.probe_result import ProbeResult, ProbeStatus
from factory_sdk.registry import Reply

_LOCAL = {"id": "local-llama", "is_default": True, "base_url": "http://localhost:8089", "env_vars": {}}
_HOSTED = {"id": "claude-api", "is_default": False, "base_url": None,
           "env_vars": {"API_KEY": "secret://claude_api_key"}, "secret_refs": [{"env_key": "API_KEY"}]}
_AGENT = {"name": "coder", "version": 1, "is_active": True,
          "model_binding": {"provider_id": "claude-api", "model": "claude-sonnet-5-5"}}


def _registry(routes):
    return lambda path, params=None: Reply(200, routes[path]) if path in routes else Reply(404, "")


def _never_probed(url):
    raise AssertionError(f"probed {url}")


def test_unreachable_default_nobody_uses_does_not_fail():
    result = probe_llm_provider({}, fetch_providers=lambda url: [_LOCAL, _HOSTED], check_url=lambda u: False,
                                fetch_registry=_registry({"/agent-definitions": [_AGENT]}))
    assert result.status is not ProbeStatus.FAIL
    assert "local-llama" in result.detail


def test_keyed_bound_provider_is_never_probed():
    result = probe_llm_provider({}, fetch_providers=lambda url: [_LOCAL, _HOSTED], check_url=_never_probed,
                                fetch_registry=_registry({"/agent-definitions": [_AGENT]}))
    assert result.status is not ProbeStatus.FAIL


def test_unreachable_bound_local_provider_still_fails():
    bound = {**_AGENT, "model_binding": {"provider_id": "local-llama", "model": "m"}}
    result = probe_llm_provider({}, fetch_providers=lambda url: [_LOCAL, _HOSTED], check_url=lambda u: False,
                                fetch_registry=_registry({"/agent-definitions": [bound]}))
    assert result.status is ProbeStatus.FAIL


def test_no_bound_agent_falls_back_to_default_provider():
    result = probe_llm_provider({}, fetch_providers=lambda url: [_LOCAL], check_url=lambda u: False,
                                fetch_registry=_registry({"/agent-definitions": []}))
    assert result.status is ProbeStatus.FAIL


_NEEDS = [
    {"name": "claude_api_key", "declared_by": [{"kind": "provider", "id": "claude-api", "env_key": "API_KEY"}]},
    {"name": "ssh_deploy_key", "declared_by": [{"kind": "loop", "id": "deploy_over_ssh", "env_key": ""}]},
    {"name": "registry_user", "declared_by": [{"kind": "loop", "id": "run_github_deploy", "env_key": ""}]},
]
_WORKERS = [{"workerId": "w1", "secretNames": ["claude_api_key"], "stale": False}]


def _secrets(default_loop):
    registry = _registry({"/secret-requirements": _NEEDS, "/agent-definitions": [_AGENT],
                          "/api/platform-settings/default-loop-template": default_loop})
    return probe_worker_secrets(registry, _registry({"/api/workers/readiness": _WORKERS}))


def test_unused_loop_secrets_warn_without_failing():
    result = _secrets({"name": "build_loop"})
    assert result.status is ProbeStatus.WARN
    assert "needed only if you run loop deploy_over_ssh" in result.detail


def test_default_loop_secret_still_fails():
    result = _secrets({"name": "deploy_over_ssh"})
    assert result.status is ProbeStatus.FAIL and "ssh_deploy_key" in result.detail


def test_preflight_does_not_block_on_warn(monkeypatch):
    warn = ProbeResult("worker_secrets", ProbeStatus.WARN, "x", "")
    monkeypatch.setattr(dev, "run_all_probes", lambda env: [warn])
    assert dev._run_doctor_or_fail({}) is None
