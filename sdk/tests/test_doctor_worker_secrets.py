"""Doctor's secret checks speak in names only: what runs need, which worker lacks it, which rows hold a literal."""
from factory_sdk.doctor_worker_secrets import probe_secret_literals, probe_worker_secrets
from factory_sdk.probe_result import ProbeStatus
from factory_sdk.registry import Reply

_REQUIREMENTS = [
    {"name": "model_api_key", "declared_by": [{"kind": "provider", "id": "hosted", "env_key": "MODEL_API_KEY"}]},
    {"name": "ssh_deploy_key", "declared_by": [{"kind": "agent", "id": "deployer", "env_key": ""}]},
]


def _registry(body, status=200):
    return lambda path, params=None: Reply(status, body)


def _workers(*workers):
    return lambda path, params=None: Reply(200, list(workers))


def _worker(worker_id, names, stale=False):
    return {"workerId": worker_id, "secretNames": names, "githubMode": "pat", "stale": stale}


def _in_use_registry(path, params=None):
    routes = {"/secret-requirements": _REQUIREMENTS, "/agent-definitions": [],
              "/api/platform-settings/default-loop-template": {"name": "entry"},
              "/loops/entry": {"graph": {"nodes": [{"ref": "agent:deployer@1"}]}, "params": []}}
    return Reply(200, routes[path])


def test_doctor_names_missing_secret_and_worker():
    result = probe_worker_secrets(
        fetch_registry=_in_use_registry,
        fetch_orchestrator=_workers(_worker("factory-worker-1", ["model_api_key"])))

    assert result.name == "worker_secrets" and result.status is ProbeStatus.FAIL
    assert "ssh_deploy_key" in result.detail and "factory-worker-1" in result.detail
    assert "model_api_key" not in result.detail
    assert "worker secrets file" in result.remediation


def test_every_worker_holding_every_name_passes():
    result = probe_worker_secrets(
        fetch_registry=_registry(_REQUIREMENTS),
        fetch_orchestrator=_workers(_worker("w1", ["model_api_key", "ssh_deploy_key"])))

    assert result.status is ProbeStatus.PASS


def test_no_requirements_passes_without_asking_any_worker():
    def never(path, params=None):
        raise AssertionError("asked the orchestrator with nothing required")

    assert probe_worker_secrets(fetch_registry=_registry([]), fetch_orchestrator=never).status is ProbeStatus.PASS


def test_requirements_with_no_reporting_worker_fail():
    result = probe_worker_secrets(fetch_registry=_registry(_REQUIREMENTS), fetch_orchestrator=_workers())

    assert result.status is ProbeStatus.FAIL and "no worker has reported" in result.detail


def test_a_stale_worker_report_is_flagged_not_trusted():
    result = probe_worker_secrets(
        fetch_registry=_registry(_REQUIREMENTS),
        fetch_orchestrator=_workers(_worker("w1", ["model_api_key", "ssh_deploy_key"], stale=True)))

    assert result.status is ProbeStatus.FAIL and "w1" in result.detail and "stale" in result.detail


def test_an_unreachable_registry_defers():
    result = probe_worker_secrets(fetch_registry=lambda p, params=None: None, fetch_orchestrator=_workers())

    assert result.status is ProbeStatus.DEFER


def test_an_unreachable_orchestrator_defers():
    result = probe_worker_secrets(fetch_registry=_registry(_REQUIREMENTS),
                                  fetch_orchestrator=lambda p, params=None: None)

    assert result.status is ProbeStatus.DEFER


def _provider(env_vars, secret_refs=()):
    return {"id": "hosted", "env_vars": env_vars, "secret_refs": list(secret_refs)}


def test_a_literal_key_is_named_by_provider_and_key_never_by_value():
    leaked = "sk-do-not-print-0123456789"
    result = probe_secret_literals(_registry([_provider({"MODEL_API_KEY": leaked, "PI_PROVIDER": "x"})]))

    assert result.name == "secret_literals" and result.status is ProbeStatus.FAIL
    assert "hosted" in result.detail and "MODEL_API_KEY" in result.detail
    assert leaked not in result.detail + result.remediation
    assert "provider set-secret" in result.remediation


def test_a_ref_missing_from_secret_refs_is_a_mismatch():
    result = probe_secret_literals(_registry([_provider({"MODEL_API_KEY": "secret://model_api_key"})]))

    assert result.status is ProbeStatus.FAIL and "MODEL_API_KEY" in result.detail


def test_refs_and_keyless_placeholders_pass():
    refs = [{"env_key": "MODEL_API_KEY", "name": "model_api_key"}]
    rows = [_provider({"MODEL_API_KEY": "secret://model_api_key"}, refs),
            {"id": "local-llama", "env_vars": {"MODEL_API_KEY": "local"}, "secret_refs": []}]

    assert probe_secret_literals(_registry(rows)).status is ProbeStatus.PASS


def test_an_unreachable_registry_defers_the_literal_check():
    assert probe_secret_literals(lambda p, params=None: None).status is ProbeStatus.DEFER


def test_a_flag_on_a_key_shaped_name_is_not_a_literal_credential():
    result = probe_secret_literals(_registry([_provider({"CLAUDE_CODE_USE_API_KEY": "1"})]))

    assert result.status is ProbeStatus.PASS
