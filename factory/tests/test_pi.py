"""Tests for direct-prompt entry points — build_pi_invocation, run_pi_direct,
and the refactored run_pi backward-compatibility path.

These tests confirm that:
- build_pi_invocation returns a cmd containing --system-prompt without touching YAML.
- run_pi_direct executes without calling _render_recipe.
- run_pi still calls _render_recipe (backward compatibility intact).
- _kill_proc_tree skips the sudo path when isolation is NoIsolation (no sudo binary
  on the worker image).
"""

from __future__ import annotations

from unittest.mock import Mock, patch

import pytest

from factory.agents.backends import _pi_process
from factory.agents.backends.pi import PiConfigFiles
from factory.agents.backends.pi import (
    PIResult,
    build_pi_invocation,
    run_pi_direct,
    run_pi,
)

# ── Shared stubs ──────────────────────────────────────────────────────────────

def _fake_result(text="done", status="completed", returncode=0, tokens=42) -> PIResult:
    return PIResult(text=text, tokens=tokens, status=status, returncode=returncode, raw_stderr="")


_FAKE_CMD = (["pi", "--mode", "rpc", "--no-session", "--system-prompt", "sys"], "/ws", {})


# ── build_pi_invocation ───────────────────────────────────────────────────────

def test_build_pi_invocation_uses_direct_system_prompt():
    """Returned cmd must carry --system-prompt with the given text, no YAML involved."""
    with patch("factory.agents.backends.pi._build_invocation", return_value=_FAKE_CMD) as mock_build:
        cmd, cwd, run_env = build_pi_invocation(
            system_prompt="You are a direct tester.",
            workspace="/ws",
            container_id=None,
            env={},
        )

    # _build_invocation must be called with our system prompt
    mock_build.assert_called_once()
    _, kwargs = mock_build.call_args
    assert kwargs["system"] == "You are a direct tester."

    # The returned cmd must contain --system-prompt (delegated from _build_invocation stub)
    assert "--system-prompt" in cmd


def test_build_pi_invocation_appends_extra_flags():
    """extra_pi_flags are appended to the cmd returned by _build_invocation."""
    base_cmd = ["pi", "--mode", "rpc"]
    with patch("factory.agents.backends.pi._build_invocation", return_value=(base_cmd, "/ws", {})):
        cmd, _, _ = build_pi_invocation(
            system_prompt="sys",
            workspace="/ws",
            container_id=None,
            env={},
            extra_pi_flags=["--verbose", "--timeout=60"],
        )

    assert "--verbose" in cmd
    assert "--timeout=60" in cmd


def test_build_pi_invocation_no_extra_flags_leaves_cmd_unchanged():
    """When extra_pi_flags is None, cmd equals what _build_invocation returns."""
    base_cmd = ["pi", "--mode", "rpc"]
    with patch("factory.agents.backends.pi._build_invocation", return_value=(base_cmd, "/ws", {})):
        cmd, _, _ = build_pi_invocation(
            system_prompt="sys",
            workspace="/ws",
            container_id=None,
            env={},
        )

    assert cmd == base_cmd


def test_build_pi_invocation_threads_isolation_to_build_invocation():
    """The resolved isolation strategy passed to build_pi_invocation must reach
    _build_invocation — not the module-default fallback. This is the seam that
    let every pi subprocess launch under agent-factory regardless of the
    isolation resolved for the role (role_runner -> run_pi -> _execute_pi ->
    build_pi_invocation used to hardcode None here, discarding the resolved
    strategy before the command was built).
    """
    sentinel_isolation = object()
    with patch("factory.agents.backends.pi._build_invocation", return_value=(["pi"], "/ws", {})) as mock_build:
        build_pi_invocation(
            system_prompt="sys",
            workspace="/ws",
            container_id=None,
            env={},
            isolation=sentinel_isolation,
        )

    args, kwargs = mock_build.call_args
    assert sentinel_isolation in args or kwargs.get("isolation") is sentinel_isolation


def test_local_cmd_no_isolation_omits_sudo_prefix():
    """With FACTORY_ISOLATION=none resolved, the built argv must contain no
    sudo -u agent-factory prefix."""
    from factory.isolation.none import NoIsolation
    from factory.agents.backends import pi

    cmd = pi._local_cmd({}, NoIsolation(), system="sys")

    assert "sudo" not in cmd


def test_local_cmd_unix_user_includes_sudo_prefix():
    """With unix_user isolation resolved, the built argv must contain the
    sudo -u <agent user> prefix."""
    from factory.isolation.unix_user import UnixUserIsolation
    from factory.agents.backends import pi

    fake_iso = Mock(spec=UnixUserIsolation)
    fake_iso.wrap_command.side_effect = lambda cmd: ["sudo", "-E", "-u", "agent-factory", "--", *cmd]

    cmd = pi._local_cmd({}, fake_iso, system="sys")

    assert "sudo" in cmd
    assert "agent-factory" in cmd


def test_execute_pi_threads_resolved_isolation_to_build_pi_invocation():
    """_execute_pi must forward its isolation argument to build_pi_invocation
    rather than letting build_pi_invocation silently default to None (which
    made _local_cmd fall back to the module-default get_isolation() strategy,
    discarding whatever role_runner had already resolved)."""
    from factory.agents.backends import pi

    sentinel_isolation = object()
    fake = _fake_result()

    with (
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi.build_pi_invocation",
              return_value=(["pi"], "/ws", {})) as mock_build_invocation,
        patch("factory.agents.backends.pi._run_subprocess", return_value=fake),
    ):
        pi._execute_pi(
            system_prompt="sys",
            task_prompt="task",
            workspace="/ws",
            container_id=None,
            env={},
            isolation=sentinel_isolation,
            log_label="test",
        )

    _, kwargs = mock_build_invocation.call_args
    assert kwargs.get("isolation") is sentinel_isolation


# ── run_pi_direct ─────────────────────────────────────────────────────────────

def test_run_pi_direct_bypasses_yaml():
    """run_pi_direct must never call _render_recipe."""
    fake = _fake_result()

    with (
        patch("factory.agents.backends.pi._render_recipe", side_effect=AssertionError("YAML must not be loaded")),
        patch("factory.agents.backends.pi._execute_pi", return_value=fake) as mock_execute,
    ):
        result = run_pi_direct(
            system_prompt="sys",
            task_prompt="task",
            workspace="/ws",
        )

    assert result is fake
    mock_execute.assert_called_once()


def test_run_pi_direct_passes_prompts_to_execute_pi():
    """run_pi_direct forwards system_prompt and task_prompt to _execute_pi."""
    fake = _fake_result()

    with patch("factory.agents.backends.pi._execute_pi", return_value=fake) as mock_execute:
        run_pi_direct(
            system_prompt="direct system",
            task_prompt="direct task",
            workspace="/ws",
            env={"PI_PROVIDER": "compat_chat"},
            extra_pi_flags=["--verbose"],
        )

    _, kwargs = mock_execute.call_args
    assert kwargs["system_prompt"] == "direct system"
    assert kwargs["task_prompt"] == "direct task"
    assert kwargs["extra_pi_flags"] == ["--verbose"]


def test_run_pi_direct_returns_pi_result():
    """run_pi_direct return value is exactly the PIResult from _execute_pi."""
    expected = _fake_result(text="agent output", tokens=99)

    with patch("factory.agents.backends.pi._execute_pi", return_value=expected):
        result = run_pi_direct(system_prompt="s", task_prompt="t", workspace="/ws")

    assert result.text == "agent output"
    assert result.tokens == 99


# ── run_pi backward compatibility ─────────────────────────────────────────────

def test_run_pi_still_renders_recipe(tmp_path):
    """run_pi must call _render_recipe — existing callers depend on YAML loading."""
    recipe = tmp_path / "coder.yaml"
    recipe.write_text("instructions: sys\nprompt: task")

    with (
        patch("factory.agents.backends.pi._HOST_RECIPES_DIR", str(tmp_path)),
        patch("factory.agents.backends.pi._execute_pi", return_value=_fake_result()) as mock_execute,
    ):
        run_pi(
            "coder.yaml",
            params={"workspace": "/ws"},
            container_id=None,
            workspace="/ws",
            env={},
        )

    # _execute_pi should have been called (recipe was rendered and forwarded)
    mock_execute.assert_called_once()
    _, kwargs = mock_execute.call_args
    assert kwargs["system_prompt"] == "sys"
    assert kwargs["task_prompt"] == "task"


# ── log_label attribution ──────────────────────────────────────────────────────
#
# A run emits many "PI subprocess" lines (one per role, up to two per role from
# retries) with nothing tying a number to a node. run_pi/run_pi_direct must
# forward an explicit label to _execute_pi so the log line self-attributes.

def test_run_pi_defaults_log_label_to_recipe_name(tmp_path):
    """Callers that don't pass log_label still get a self-attributing default."""
    recipe = tmp_path / "coder.yaml"
    recipe.write_text("instructions: sys\nprompt: task")

    with (
        patch("factory.agents.backends.pi._HOST_RECIPES_DIR", str(tmp_path)),
        patch("factory.agents.backends.pi._execute_pi", return_value=_fake_result()) as mock_execute,
    ):
        run_pi("coder.yaml", params={"workspace": "/ws"}, container_id=None, workspace="/ws", env={})

    _, kwargs = mock_execute.call_args
    assert kwargs["log_label"] == "coder.yaml"


def test_run_pi_forwards_explicit_log_label(tmp_path):
    """role_runner passes role name + attempt number explicitly — must reach _execute_pi verbatim."""
    recipe = tmp_path / "coder.yaml"
    recipe.write_text("instructions: sys\nprompt: task")

    with (
        patch("factory.agents.backends.pi._HOST_RECIPES_DIR", str(tmp_path)),
        patch("factory.agents.backends.pi._execute_pi", return_value=_fake_result()) as mock_execute,
    ):
        run_pi(
            "coder.yaml", params={"workspace": "/ws"}, container_id=None, workspace="/ws", env={},
            log_label="coder attempt 1/2",
        )

    _, kwargs = mock_execute.call_args
    assert kwargs["log_label"] == "coder attempt 1/2"


def test_run_pi_direct_defaults_log_label():
    """run_pi_direct callers (generic executor) get a sensible default label too."""
    with patch("factory.agents.backends.pi._execute_pi", return_value=_fake_result()) as mock_execute:
        run_pi_direct(system_prompt="s", task_prompt="t", workspace="/ws")

    _, kwargs = mock_execute.call_args
    assert kwargs["log_label"] == "direct"


# ── _kill_proc_tree / _sudo_kill — isolation gating ───────────────────────────
#
# Worker Docker image (FACTORY_ISOLATION=none) has no sudo binary. Prior to the
# fix, _kill_proc_tree unconditionally called _sudo_kill → FileNotFoundError
# propagated and failed workflows. These tests lock in the gate.

def test_kill_proc_tree_with_no_isolation_skips_sudo(monkeypatch):
    """NoIsolation must never invoke _sudo_kill — worker has no sudo binary."""
    from factory.agents.backends import pi
    from factory.isolation.none import NoIsolation

    sudo_called = False
    direct_called = False

    def fake_sudo_kill(pids, isolation):
        nonlocal sudo_called
        sudo_called = True
        return True

    def fake_direct_kill(pids):
        nonlocal direct_called
        direct_called = True
        return (pids, [])

    def fake_enumerate(root_pid):
        return (["123", "456"], [123, 456])

    monkeypatch.setattr(_pi_process, "_sudo_kill", fake_sudo_kill)
    monkeypatch.setattr(_pi_process, "_direct_kill", fake_direct_kill)
    monkeypatch.setattr(_pi_process, "_enumerate_pids", fake_enumerate)

    pi._kill_proc_tree(root_pid=123, isolation=NoIsolation())

    assert not sudo_called, "NoIsolation must not invoke _sudo_kill"
    assert direct_called, "NoIsolation must fall through to _direct_kill"


def test_kill_proc_tree_with_unix_user_isolation_uses_sudo(monkeypatch):
    """UnixUserIsolation must invoke _sudo_kill and skip _direct_kill on success."""
    from factory.agents.backends import pi
    from factory.isolation.unix_user import UnixUserIsolation

    # UnixUserIsolation.__init__ runs `id <user>` and checks sudo on PATH. Use a
    # Mock(spec=...) so isinstance() passes without needing real OS state.
    fake_iso = Mock(spec=UnixUserIsolation)
    fake_iso._user = "agent-factory"

    sudo_called = False
    direct_called = False

    def fake_sudo_kill(pids, isolation):
        nonlocal sudo_called
        sudo_called = True
        return True  # success

    def fake_direct_kill(pids):
        nonlocal direct_called
        direct_called = True
        return (pids, [])

    def fake_enumerate(root_pid):
        return (["123"], [123])

    monkeypatch.setattr(_pi_process, "_sudo_kill", fake_sudo_kill)
    monkeypatch.setattr(_pi_process, "_direct_kill", fake_direct_kill)
    monkeypatch.setattr(_pi_process, "_enumerate_pids", fake_enumerate)

    pi._kill_proc_tree(root_pid=123, isolation=fake_iso)

    assert sudo_called, "UnixUserIsolation must invoke _sudo_kill"
    assert not direct_called, "UnixUserIsolation sudo success should skip _direct_kill"


def test_sudo_kill_returns_false_when_sudo_missing(monkeypatch):
    """Defense-in-depth: if sudo is gone, _sudo_kill returns False instead of raising."""
    import subprocess
    from unittest.mock import Mock
    from factory.agents.backends import pi
    from factory.isolation.unix_user import UnixUserIsolation

    isolation = Mock(spec=UnixUserIsolation)
    isolation._user = "agent-factory"

    def fake_run(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "sudo")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert pi._sudo_kill(["123"], isolation) is False


# ── _direct_kill / _kill_proc_tree — honest kill reporting (task #28, Defect B) ─
#
# A PermissionError on os.kill means the pid is owned by another OS user and
# this call CANNOT have killed it. The prior code swallowed PermissionError
# and _kill_proc_tree logged "killed pids ... directly" unconditionally, so a
# process that survived the kill attempt was reported as dead — orphaning
# real `pi` subprocesses run under unix_user isolation while tests waited
# forever for output that would never come.

def test_direct_kill_reports_permission_denied_pid_as_failed(monkeypatch):
    """A pid owned by another OS user must come back in `failed`, not silently
    be treated the same as a pid that was actually killed."""
    from factory.agents.backends import pi

    def fake_os_kill(pid, sig):
        if pid == 222:
            raise PermissionError()

    monkeypatch.setattr(_pi_process.os, "kill", fake_os_kill)

    killed, failed = pi._direct_kill([111, 222])

    assert killed == [111]
    assert failed == [222]


def test_direct_kill_treats_already_gone_pid_as_killed(monkeypatch):
    """ProcessLookupError means the process already exited — genuine success,
    not a failure to report."""
    from factory.agents.backends import pi

    def fake_os_kill(pid, sig):
        raise ProcessLookupError()

    monkeypatch.setattr(_pi_process.os, "kill", fake_os_kill)

    killed, failed = pi._direct_kill([111])

    assert killed == [111]
    assert failed == []


def test_kill_proc_tree_warns_about_pids_it_could_not_kill(monkeypatch, caplog):
    """A pid _direct_kill could not kill must surface as a WARNING naming the
    pid — and must never appear in the "killed ... directly" success log."""
    import logging
    from factory.agents.backends import pi
    from factory.isolation.none import NoIsolation

    monkeypatch.setattr(_pi_process, "_enumerate_pids", lambda root_pid: (["111", "222"], [111, 222]))
    monkeypatch.setattr(_pi_process, "_direct_kill", lambda pids: ([111], [222]))

    with caplog.at_level(logging.WARNING):
        pi._kill_proc_tree(root_pid=111, isolation=NoIsolation())

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("222" in w for w in warnings), "must warn naming the pid it could not kill"

    info_records = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert not any("222" in msg and "killed" in msg for msg in info_records), (
        "a pid that survived the kill attempt must never be logged as killed"
    )
