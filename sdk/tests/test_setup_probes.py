"""Doctor probes for the two fresh-install blockers: agents with no model, and
sandbox images nobody built. Both are pure functions of injected seams."""
from types import SimpleNamespace

from factory_sdk.doctor import ProbeStatus
from factory_sdk.registry import Reply
from pathlib import Path

from factory_sdk.setup_probes import probe_agent_models, probe_sandbox_images

COMPOSE_ENV = {"FACTORY_COMPOSE_FILE": str(Path(__file__).parent / "fixtures" / "compose_with_build_profile.yml")}
SANDBOX_IMAGES = ("fake-sandbox-alpha:latest", "fake-sandbox-beta:dev", "fake-sidecar:dev")
SANDBOX_BUILD_COMMAND = "docker compose --profile build build sandbox-alpha sidecar"  # alpha and sidecar are the missing ones

MODEL_FIX = "factory setup-model <model>"


def _docker(missing=(), daemon_error=""):
    def run_cmd(cmd, **kw):
        image = cmd[-1]
        if daemon_error:
            return SimpleNamespace(returncode=1, stdout="", stderr=daemon_error)
        if image in missing:
            return SimpleNamespace(returncode=1, stdout="", stderr=f"Error: No such image: {image}")
        return SimpleNamespace(returncode=0, stdout="sha256:abc", stderr="")
    return run_cmd


def test_images_all_present_passes():
    assert probe_sandbox_images(COMPOSE_ENV, run_cmd=_docker()).status is ProbeStatus.PASS


def test_missing_images_fail_naming_them_and_the_build_command():
    result = probe_sandbox_images(COMPOSE_ENV, run_cmd=_docker(missing={SANDBOX_IMAGES[0], SANDBOX_IMAGES[2]}))

    assert result.status is ProbeStatus.FAIL
    assert SANDBOX_IMAGES[0] in result.detail and SANDBOX_IMAGES[2] in result.detail
    assert SANDBOX_IMAGES[1] not in result.detail
    assert SANDBOX_BUILD_COMMAND in result.remediation


def test_a_daemon_error_is_not_reported_as_missing_images():
    result = probe_sandbox_images(COMPOSE_ENV, run_cmd=_docker(daemon_error="Cannot connect to the Docker daemon"))

    assert result.status is ProbeStatus.DEFER
    assert "Cannot connect" in result.detail


def test_missing_docker_binary_defers():
    def no_docker(cmd, **kw):
        raise FileNotFoundError("docker")

    assert probe_sandbox_images(COMPOSE_ENV, run_cmd=no_docker).status is ProbeStatus.DEFER


def _registry(loops, agents, default="entry"):
    """Real-shaped registry answers keyed by path; anything else is a 404."""
    def fetch(path, params=None):
        if path == "/api/platform-settings/default-loop-template":
            return Reply(200, {"name": default})
        if path in loops:
            return Reply(200, loops[path])
        if path in agents:
            return Reply(200, agents[path])
        return Reply(404, {"detail": "not found"})
    return fetch


def _loop(*refs, params=None):
    return {"graph": {"nodes": [{"ref": r} for r in refs], "edges": []}, "params": params or []}


def _agent(model=None, is_active=True):
    return {"model_binding": {"model": model} if model else None, "is_active": is_active}


def test_registry_unreachable_defers():
    assert probe_agent_models({}, fetch=lambda path, params=None: None).status is ProbeStatus.DEFER


def test_no_default_loop_defers_rather_than_claiming_health():
    result = probe_agent_models({}, fetch=_registry({}, {}, default=None))

    assert result.status is ProbeStatus.DEFER
    assert "default loop" in result.detail.lower()


def test_unbound_agent_in_the_default_loop_fails_with_the_fix_command():
    fetch = _registry(
        {"/loops/entry": _loop("agent:coder@4", "agent:tester@2")},
        {"/agent-definitions/coder": _agent(), "/agent-definitions/tester": _agent("m")})

    result = probe_agent_models({}, fetch=fetch)

    assert result.status is ProbeStatus.FAIL
    assert "coder@4" in result.detail and "tester" not in result.detail
    assert MODEL_FIX in result.remediation


def test_agents_of_nested_loops_and_slot_defaults_are_checked():
    fetch = _registry(
        {"/loops/entry": _loop("${child}", params=[{"name": "child", "default": "inner@3"}]),
         "/loops/inner": _loop("agent:reviewer@1")},
        {"/agent-definitions/reviewer": _agent()})

    result = probe_agent_models({}, fetch=fetch)

    assert result.status is ProbeStatus.FAIL and "reviewer@1" in result.detail


def test_inactive_unbound_agent_is_ignored():
    fetch = _registry({"/loops/entry": _loop("agent:coder@4")},
                      {"/agent-definitions/coder": _agent(is_active=False)})

    assert probe_agent_models({}, fetch=fetch).status is ProbeStatus.PASS


def test_every_agent_bound_passes():
    fetch = _registry({"/loops/entry": _loop("agent:coder@4")},
                      {"/agent-definitions/coder": _agent("m")})

    assert probe_agent_models({}, fetch=fetch).status is ProbeStatus.PASS


def test_a_loop_the_registry_lacks_fails_naming_it_instead_of_passing():
    result = probe_agent_models({}, fetch=_registry({}, {}))

    assert result.status is ProbeStatus.FAIL
    assert "entry" in result.detail


def test_an_unreadable_compose_file_fails_naming_it():
    result = probe_sandbox_images({"FACTORY_COMPOSE_FILE": "/nowhere/c.yml"}, run_cmd=_docker())

    assert result.status is ProbeStatus.FAIL
    assert "/nowhere/c.yml" in result.detail
