import subprocess
from factory_sdk.doctor import ProbeResult, ProbeStatus, probe_github_token, probe_llm_provider, probe_docker


def test_probe_result_pass_has_empty_remediation():
    r = ProbeResult(name="x", status=ProbeStatus.PASS, detail="ok", remediation="")
    assert r.status is ProbeStatus.PASS
    assert r.remediation == ""


def test_probe_result_fail_carries_remediation():
    r = ProbeResult(name="x", status=ProbeStatus.FAIL, detail="missing", remediation="set FOO")
    assert r.status is ProbeStatus.FAIL
    assert r.remediation == "set FOO"


def test_github_token_missing_fails():
    result = probe_github_token(env={})
    assert result.status is ProbeStatus.FAIL
    assert result.name == "GITHUB_TOKEN"
    assert "missing" in result.detail.lower()
    assert "GITHUB_TOKEN=" in result.remediation


def test_github_token_placeholder_fails():
    result = probe_github_token(env={"GITHUB_TOKEN": "ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"})
    assert result.status is ProbeStatus.FAIL
    assert "placeholder" in result.detail.lower()


def test_github_token_real_passes():
    result = probe_github_token(env={"GITHUB_TOKEN": "ghp_realtoken1234567890abcdef"})
    assert result.status is ProbeStatus.PASS
    assert result.detail  # non-empty
    assert result.remediation == ""


_COMPOSE = str(__import__("pathlib").Path(__file__).parent / "fixtures" / "compose_with_build_profile.yml")
_LLAMA_PROVIDER = {
    "id": "local-llama", "agent_provider": "openai",
    "base_url": "http://localhost:8089",
    "env_vars": {"OPENAI_BASE_URL": "http://localhost:8089/v1"},
    "is_default": True,
}
# A CLI/OAuth-driven provider row (no HTTP endpoint) — doctor.py must not
# special-case this by vendor; it's exercised purely as "a default provider
# without a base_url", the same generic path any such row takes.
_NO_ENDPOINT_PROVIDER = {
    "id": "claude-code", "agent_provider": "claude-code",
    "base_url": None, "env_vars": {}, "is_default": True,
}


def test_llm_provider_registry_unreachable_defers():
    # Doctor gates `factory dev`, which boots the registry — neither a hard
    # FAIL (deadlocks first boot) nor a bare PASS (Silent Fallback: claims a
    # check it could not perform) is correct. DEFER must be explicit.
    r = probe_llm_provider({}, fetch_providers=lambda url: None)
    assert r.status is ProbeStatus.DEFER
    assert "not reachable" in r.detail.lower()
    assert "deferred" in r.detail.lower() or "unchecked" in r.detail.lower()


def test_llm_provider_uses_env_registry_url():
    seen = []

    def fake_fetch(url):
        seen.append(url)
        return None

    probe_llm_provider({"FACTORY_CONTEXT_SERVICE_URL": "http://ctx:9999"},
                       fetch_providers=fake_fetch)
    assert seen == ["http://ctx:9999"]


def test_llm_provider_no_default_provider_fails():
    r = probe_llm_provider(
        {}, fetch_providers=lambda url: [{**_LLAMA_PROVIDER, "is_default": False}]
    )
    assert r.status is ProbeStatus.FAIL
    assert "default" in r.detail.lower()


def test_llm_provider_local_llama_reachable_passes_without_token():
    # The WS6 acceptance: a local-llama operator with no CLAUDE_CODE_OAUTH_TOKEN
    # passes doctor.
    r = probe_llm_provider(
        {},
        fetch_providers=lambda url: [_LLAMA_PROVIDER],
        check_url=lambda url: True,
    )
    assert r.status is ProbeStatus.PASS


def test_llm_provider_local_llama_unreachable_fails():
    r = probe_llm_provider(
        {},
        fetch_providers=lambda url: [_LLAMA_PROVIDER],
        check_url=lambda url: False,
    )
    assert r.status is ProbeStatus.FAIL
    assert "http://localhost:8089" in r.detail


def test_llm_provider_without_base_url_defers():
    # A provider row with no HTTP endpoint (CLI/OAuth-style) is legitimately
    # unprobeable — FAIL would report a state doctor never sensed and block
    # `factory dev` on a valid configuration; DEFER says exactly what
    # happened: the check could not run.
    bare = {"id": "local-llama", "agent_provider": "openai",
            "base_url": None, "env_vars": {}, "is_default": True}
    r = probe_llm_provider({}, fetch_providers=lambda url: [bare],
                           check_url=lambda url: True)
    assert r.status is ProbeStatus.DEFER
    assert "base_url" in r.detail
    assert "cannot probe" in r.detail.lower()


def test_llm_provider_default_without_base_url_defers_generically_regardless_of_family():
    # WS6 tightened: doctor has NO per-vendor branch. A default provider with
    # no base_url defers the exact same generic way no matter what
    # agent_provider family it declares — doctor never special-cases a
    # vendor id or asks for a vendor-specific credential env var.
    r = probe_llm_provider({}, fetch_providers=lambda url: [_NO_ENDPOINT_PROVIDER])
    assert r.status is ProbeStatus.DEFER
    assert "base_url" in r.detail
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in r.detail
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in r.remediation


class _FakeProc:
    def __init__(self, returncode: int, stderr: str = ""):
        self.returncode = returncode
        self.stderr = stderr
        self.stdout = ""


def test_docker_running_passes():
    def fake_run(cmd, **kw):
        assert cmd == ["docker", "info"]
        return _FakeProc(returncode=0)
    r = probe_docker(run_cmd=fake_run)
    assert r.status is ProbeStatus.PASS


def test_docker_not_running_fails():
    def fake_run(cmd, **kw):
        return _FakeProc(returncode=1, stderr="Cannot connect to the Docker daemon")
    r = probe_docker(run_cmd=fake_run)
    assert r.status is ProbeStatus.FAIL
    assert "docker" in r.remediation.lower()


def test_docker_missing_binary_fails():
    def fake_run(cmd, **kw):
        raise FileNotFoundError("docker")
    r = probe_docker(run_cmd=fake_run)
    assert r.status is ProbeStatus.FAIL
    assert "install" in r.remediation.lower()


def test_docker_that_does_not_answer_in_time_fails_instead_of_crashing():
    def fake_run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])
    r = probe_docker(run_cmd=fake_run)
    assert r.status is ProbeStatus.FAIL
    assert "did not answer" in r.detail


from factory_sdk.doctor import probe_factory_dir, probe_host_python


def test_factory_dir_unset_fails():
    r = probe_factory_dir({}, exists=lambda p: True)
    assert r.status is ProbeStatus.FAIL
    assert "HOST_FACTORY_DIR" in r.detail


def test_factory_dir_does_not_exist_fails():
    r = probe_factory_dir({"HOST_FACTORY_DIR": "/nope"}, exists=lambda p: False)
    assert r.status is ProbeStatus.FAIL
    assert "/nope" in r.detail


def test_factory_dir_exists_passes():
    r = probe_factory_dir({"HOST_FACTORY_DIR": "/here"}, exists=lambda p: True)
    assert r.status is ProbeStatus.PASS


def test_host_python_unset_fails():
    r = probe_host_python({}, exists=lambda p: True)
    assert r.status is ProbeStatus.FAIL


def test_host_python_missing_binary_fails():
    r = probe_host_python({"HOST_PYTHON_EXECUTABLE": "/no/python"}, exists=lambda p: False)
    assert r.status is ProbeStatus.FAIL


def test_host_python_present_passes():
    r = probe_host_python(
        {"HOST_PYTHON_EXECUTABLE": "/usr/bin/python"}, exists=lambda p: True
    )
    assert r.status is ProbeStatus.PASS


from factory_sdk.doctor import probe_github_app_permissions, run_all_probes


def test_github_app_permissions_missing_env_fails():
    r = probe_github_app_permissions({})
    assert r.status is ProbeStatus.FAIL
    assert "GITHUB_APP_ID" in r.detail


def test_github_app_permissions_configured_passes():
    r = probe_github_app_permissions({
        "GITHUB_APP_ID": "12345",
        "GITHUB_APP_INSTALLATION_ID": "67890",
    })
    assert r.status is ProbeStatus.PASS


def test_github_app_permissions_missing_workflows_fails():
    def fake_fetch(app_id, install_id):
        return {"contents": "write", "pull_requests": "write", "actions": "write"}
    r = probe_github_app_permissions(
        {"GITHUB_APP_ID": "1", "GITHUB_APP_INSTALLATION_ID": "2"},
        fetch_permissions=fake_fetch,
    )
    assert r.status is ProbeStatus.FAIL
    assert "workflows" in r.detail


def test_github_app_permissions_all_present_passes():
    def fake_fetch(app_id, install_id):
        return {"contents": "write", "pull_requests": "write",
                "workflows": "write", "actions": "write",
                "secrets": "write", "administration": "write"}
    r = probe_github_app_permissions(
        {"GITHUB_APP_ID": "1", "GITHUB_APP_INSTALLATION_ID": "2"},
        fetch_permissions=fake_fetch,
    )
    assert r.status is ProbeStatus.PASS


def _REGISTRY_WITH_BOUND_AGENTS(path, params=None):
    """A healthy registry whose default loop pins one agent that declares a model."""
    from factory_sdk.registry import Reply
    answers = {
        "/api/platform-settings/default-loop-template": {"name": "entry"},
        "/loops/entry": {"graph": {"nodes": [{"ref": "agent:coder@1"}]}, "params": []},
        "/agent-definitions/coder": {"model_binding": {"model": "m"}, "is_active": True},
    }
    return Reply(200, [] if path in ("/secret-requirements", "/providers", "/agent-definitions") else answers[path])


def test_run_all_probes_aggregates_results():
    from factory_sdk.doctor_pat import TokenIdentity
    results = run_all_probes(
        fetch_token_identity=lambda token: TokenIdentity(200, "octo-dev", "repo, workflow", ""),
        env={"GITHUB_TOKEN": "ghp_real",
             "HOST_FACTORY_DIR": "/x", "HOST_PYTHON_EXECUTABLE": "/x/python",
             "GITHUB_APP_PRIVATE_KEY_PATH": "/x/key.pem",
             "GITHUB_APP_ID": "1", "GITHUB_APP_INSTALLATION_ID": "2",
             "FACTORY_COMPOSE_FILE": _COMPOSE},
        run_cmd=lambda *a, **kw: _FakeProc(0),
        dir_exists=lambda p: True,
        file_exists=lambda p: True,
        fetch_providers=lambda url: [_LLAMA_PROVIDER],
        check_url=lambda url: True,
        fetch_registry=_REGISTRY_WITH_BOUND_AGENTS,
    )
    assert len(results) == 12
    assert all(r.status is ProbeStatus.PASS for r in results)


def test_run_all_probes_failure_returns_in_order():
    results = run_all_probes(
        env={},
        run_cmd=lambda *a, **kw: _FakeProc(0),
        dir_exists=lambda p: True,
        file_exists=lambda p: True,
        fetch_providers=lambda url: None,
    )
    names = [r.name for r in results]
    assert names == ["GITHUB_TOKEN", "llm_provider", "docker", "sandbox_images",
                     "HOST_FACTORY_DIR", "HOST_PYTHON_EXECUTABLE",
                     "github_app_private_key", "github_app_permissions", "agent_models", "codespaces", "worker_secrets", "secret_literals"]


from factory_sdk.doctor import probe_github_app_private_key


def test_private_key_missing_both_forms_fails():
    result = probe_github_app_private_key(env={}, exists=lambda p: False)
    assert result.status is ProbeStatus.FAIL
    assert "GITHUB_APP_PRIVATE_KEY_PATH" in result.remediation


def test_private_key_path_set_but_file_missing_fails():
    result = probe_github_app_private_key(
        env={"GITHUB_APP_PRIVATE_KEY_PATH": "/nope.pem"}, exists=lambda p: False,
    )
    assert result.status is ProbeStatus.FAIL
    assert "/nope.pem" in result.detail


def test_private_key_path_set_and_file_exists_passes():
    result = probe_github_app_private_key(
        env={"GITHUB_APP_PRIVATE_KEY_PATH": "/real.pem"}, exists=lambda p: True,
    )
    assert result.status is ProbeStatus.PASS


def test_private_key_raw_string_env_var_passes_without_file_check():
    result = probe_github_app_private_key(
        env={"GITHUB_APP_PRIVATE_KEY": "-----BEGIN RSA PRIVATE KEY-----\nfake\n"},
        exists=lambda p: False,
    )
    assert result.status is ProbeStatus.PASS


def test_run_all_probes_passes_with_github_token_only():
    from factory_sdk.doctor_pat import TokenIdentity
    results = run_all_probes(
        env={"GITHUB_TOKEN": "ghp_real", "HOST_FACTORY_DIR": "/x", "HOST_PYTHON_EXECUTABLE": "/x/python",
             "FACTORY_COMPOSE_FILE": _COMPOSE},
        fetch_token_identity=lambda token: TokenIdentity(200, "octo-dev", "repo, workflow", ""),
        run_cmd=lambda *a, **kw: _FakeProc(0),
        dir_exists=lambda p: True,
        file_exists=lambda p: True,
        fetch_providers=lambda url: [_LLAMA_PROVIDER],
        check_url=lambda url: True,
        fetch_registry=_REGISTRY_WITH_BOUND_AGENTS,
    )
    assert all(r.status is ProbeStatus.PASS for r in results)


def test_run_all_probes_passes_with_github_app_only():
    results = run_all_probes(
        env={
            "HOST_FACTORY_DIR": "/x",
            "HOST_PYTHON_EXECUTABLE": "/x/python",
            "GITHUB_APP_PRIVATE_KEY_PATH": "/x/key.pem",
            "GITHUB_APP_ID": "1",
            "GITHUB_APP_INSTALLATION_ID": "2",
            "FACTORY_COMPOSE_FILE": _COMPOSE,
        },
        run_cmd=lambda *a, **kw: _FakeProc(0),
        dir_exists=lambda p: True,
        file_exists=lambda p: True,
        fetch_providers=lambda url: [_LLAMA_PROVIDER],
        check_url=lambda url: True,
        fetch_registry=_REGISTRY_WITH_BOUND_AGENTS,
    )
    assert all(r.status is ProbeStatus.PASS for r in results)
