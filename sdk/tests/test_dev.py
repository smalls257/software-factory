import json
import sys
from pathlib import Path

COMPOSE_FIXTURE = Path(__file__).parent / "fixtures" / "compose_with_build_profile.yml"

from unittest.mock import MagicMock, patch
from factory_sdk.doctor import ProbeResult, ProbeStatus
from factory_sdk.dev import service_health_states, wait_until_healthy, WaitResult


def test_service_health_states_parses_compose_ps_json():
    fake_stdout = "\n".join([
        json.dumps({"Service": "postgres", "Health": "healthy", "State": "running"}),
        json.dumps({"Service": "redis", "Health": "starting", "State": "running"}),
        json.dumps({"Service": "orchestrator", "Health": "", "State": "running"}),
    ])

    class _Proc:
        returncode = 0
        stdout = fake_stdout
        stderr = ""

    def fake_run(cmd, **kw):
        assert cmd[:3] == ["docker", "compose", "ps"]
        return _Proc()

    states = service_health_states(run_cmd=fake_run)
    assert states == {
        "postgres": "healthy",
        "redis": "starting",
        "orchestrator": "running",  # services without healthcheck use State
    }


def test_service_health_states_returns_empty_on_compose_failure():
    class _Proc:
        returncode = 1
        stdout = ""
        stderr = "no compose project"
    states = service_health_states(run_cmd=lambda *a, **kw: _Proc())
    assert states == {}


def test_wait_until_healthy_returns_ok_when_all_healthy():
    states_seq = iter([
        {"a": "starting", "b": "running"},
        {"a": "healthy", "b": "running"},
    ])
    result = wait_until_healthy(
        required={"a", "b"},
        states_provider=lambda: next(states_seq),
        sleep=lambda _: None,
        timeout_seconds=10,
    )
    assert isinstance(result, WaitResult)
    assert result.ok is True
    assert result.lagging == set()


def test_wait_until_healthy_times_out_with_lagging_services():
    states = {"a": "healthy", "b": "starting", "c": "unhealthy"}
    result = wait_until_healthy(
        required={"a", "b", "c"},
        states_provider=lambda: states,
        sleep=lambda _: None,
        timeout_seconds=0,  # one cycle then timeout
    )
    assert result.ok is False
    assert result.lagging == {"b", "c"}


def test_dump_recent_logs_runs_compose_logs_per_service(capsys):
    from factory_sdk.dev import dump_recent_logs

    seen = []

    class _Proc:
        returncode = 0
        stdout = "log line\n"
        stderr = ""

    def fake_run(cmd, **kw):
        seen.append(cmd)
        return _Proc()

    dump_recent_logs(services={"postgres", "redis"}, run_cmd=fake_run, lines=20)
    err = capsys.readouterr().err
    cmds = [tuple(c[:5]) for c in seen]
    assert ("docker", "compose", "logs", "--tail", "20") in cmds
    assert "postgres" in err or "redis" in err


def _ok_probe(name: str) -> ProbeResult:
    return ProbeResult(name=name, status=ProbeStatus.PASS, detail="ok", remediation="")


def test_cmd_dev_aborts_when_doctor_fails(capsys):
    failing = [ProbeResult(name="x", status=ProbeStatus.FAIL, detail="bad", remediation="fix x")]
    with patch("factory_sdk.dev.run_all_probes", return_value=failing):
        from factory_sdk.dev import cmd_dev
        rc = cmd_dev(required_services={"a"})
    assert rc == 1
    err = capsys.readouterr().err
    assert "fix x" in err


def test_cmd_dev_runs_compose_up_then_waits():
    calls = []

    class _Proc:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return _Proc()

    with patch("factory_sdk.dev.run_all_probes", return_value=[_ok_probe("x")]):
        with patch("factory_sdk.dev.wait_until_healthy",
                   return_value=__import__("factory_sdk.dev", fromlist=["WaitResult"]).WaitResult(ok=True, lagging=set())):
            from factory_sdk.dev import cmd_dev
            rc = cmd_dev(
                required_services={"postgres"},
                run_cmd=fake_run,
                env={"FACTORY_COMPOSE_FILE": str(COMPOSE_FIXTURE)},
            )
    assert rc == 0
    up = next(c for c in calls if c[:3] == ["docker", "compose", "up"])
    assert "-d" in up


def test_cmd_dev_dumps_logs_on_healthcheck_timeout(capsys):
    class _Proc:
        returncode = 0
        stdout = "tail content"
        stderr = ""

    fake_wait = __import__("factory_sdk.dev", fromlist=["WaitResult"]).WaitResult(
        ok=False, lagging={"orchestrator"})

    with patch("factory_sdk.dev.run_all_probes", return_value=[_ok_probe("x")]):
        with patch("factory_sdk.dev.wait_until_healthy", return_value=fake_wait):
            from factory_sdk.dev import cmd_dev
            rc = cmd_dev(
                required_services={"orchestrator"},
                run_cmd=lambda *a, **kw: _Proc(),
                env={"FACTORY_COMPOSE_FILE": str(COMPOSE_FIXTURE)},
            )
    assert rc == 1
    err = capsys.readouterr().err
    assert "orchestrator" in err
    assert "tail content" in err


def test_default_required_services_tracks_frontend_and_has_no_temporal():
    from factory_sdk.dev import DEFAULT_REQUIRED_SERVICES

    assert "frontend" in DEFAULT_REQUIRED_SERVICES
    assert "temporal" not in DEFAULT_REQUIRED_SERVICES
    assert {"postgres", "redis", "frontend", "orchestrator", "context-service", "factory-worker"} <= DEFAULT_REQUIRED_SERVICES


import pytest
from types import SimpleNamespace

from pathlib import Path

from factory_sdk.compose_images import build_profile_images

COMPOSE = Path(__file__).parent / "fixtures" / "compose_with_build_profile.yml"
SANDBOX_SERVICES = build_profile_images(COMPOSE)
SANDBOX_IMAGES = tuple(SANDBOX_SERVICES)


@pytest.fixture(autouse=True)
def _no_live_registry(monkeypatch):
    """cmd_dev's closing model hint must not reach for a real registry in unit tests."""
    deferred = ProbeResult("agent_models", ProbeStatus.DEFER, "not reachable", "")
    monkeypatch.setattr("factory_sdk.dev.probe_agent_models", lambda env: deferred)


def _docker_with(present, calls, build_rc=0):
    def run_cmd(cmd, **kw):
        calls.append(cmd)
        if cmd[:3] == ["docker", "image", "inspect"]:
            ok = cmd[-1] in present
            return SimpleNamespace(returncode=0 if ok else 1, stdout="", stderr="" if ok else "No such image")
        is_build = "build" in cmd[3:4] or cmd[:4] == ["docker", "compose", "--profile", "build"]
        return SimpleNamespace(returncode=build_rc if is_build else 0, stdout="", stderr="boom")
    return run_cmd


def _dev(run_cmd, probes):
    from factory_sdk.dev import WaitResult, cmd_dev
    with patch("factory_sdk.dev.run_all_probes", return_value=probes):
        with patch("factory_sdk.dev.wait_until_healthy", return_value=WaitResult(ok=True, lagging=set())):
            return cmd_dev(required_services={"a"}, run_cmd=run_cmd, env={"FACTORY_COMPOSE_FILE": str(COMPOSE)})


def _images_fail_probe():
    return ProbeResult("sandbox_images", ProbeStatus.FAIL, "sandbox images not built", "docker compose ...")


def test_cmd_dev_builds_only_the_missing_sandbox_images_before_compose_up(capsys):
    calls = []
    present = {SANDBOX_IMAGES[0]}

    rc = _dev(_docker_with(present, calls), [_ok_probe("x"), _images_fail_probe()])

    assert rc == 0
    build = next(c for c in calls if "build" in c)
    expected = [SANDBOX_SERVICES[i] for i in SANDBOX_IMAGES if i not in present]
    assert build == ["docker", "compose", "--profile", "build", "build", *expected]
    assert calls.index(build) < next(i for i, c in enumerate(calls) if c[:3] == ["docker", "compose", "up"])
    assert "Building sandbox images" in capsys.readouterr().out


def test_the_image_probe_alone_failing_does_not_stop_dev():
    calls = []

    assert _dev(_docker_with(set(), calls), [_images_fail_probe()]) == 0


def test_cmd_dev_skips_the_build_when_every_image_exists():
    calls = []

    _dev(_docker_with(set(SANDBOX_IMAGES), calls), [_ok_probe("x")])

    assert not any("--profile" in c for c in calls)


def test_a_failed_image_build_stops_dev_before_compose_up(capsys):
    calls = []

    rc = _dev(_docker_with(set(), calls, build_rc=1), [_ok_probe("x")])

    assert rc == 1
    assert not any(c[:3] == ["docker", "compose", "up"] for c in calls)
    assert "sandbox image build failed" in capsys.readouterr().err.lower()


def test_another_failing_probe_still_blocks_dev_even_with_images_missing(capsys):
    other = ProbeResult("docker", ProbeStatus.FAIL, "down", "start docker")

    rc = _dev(_docker_with(set(), []), [other, _images_fail_probe()])

    assert rc == 1
    err = capsys.readouterr().err
    assert "start docker" in err and "sandbox_images" not in err


def test_cmd_dev_points_at_setup_model_when_agents_have_no_model(monkeypatch, capsys):
    unbound = ProbeResult("agent_models", ProbeStatus.FAIL, "agents with no model: coder@4", "factory setup-model <model>")
    monkeypatch.setattr("factory_sdk.dev.probe_agent_models", lambda env: unbound)

    rc = _dev(_docker_with(set(SANDBOX_IMAGES), []), [_ok_probe("x")])

    assert rc == 0
    assert "factory setup-model <model>" in capsys.readouterr().out
