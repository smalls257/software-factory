"""A timed-out local command is stopped together with everything it started,
including across the sudo boundary of unix_user isolation.

subprocess.run(timeout=) SIGKILLs only its direct child. Under unix_user that
child is `sudo -u <agent> ... cmd`: SIGKILL cannot be relayed, so the
agent-user command was orphaned and kept running (reproduced: the stand-in
`sleep` survived as the agent user). These run real processes and check by a
unique marker that nothing is left.
"""

from __future__ import annotations

import subprocess
import time
import uuid

import pytest

from factory.isolation.bounded_run import _GRACE_S, run_bounded

# A timeout must return promptly, not when the stray process happens to exit.
_PROMPT_S = 1 + _GRACE_S + 2


def _timed_out_promptly(command: list[str]) -> None:
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded(command, cwd="/tmp", env=None, timeout=1)
    assert time.monotonic() - started < _PROMPT_S


def _marker() -> str:
    # A unique sleep duration doubles as a pgrep-able process marker.
    return f"{100 + uuid.uuid4().int % 10_000 / 1000:.3f}"


def _still_running(pattern: str, user: str | None = None) -> str:
    # Pause briefly so the kernel has reaped what was signalled.
    time.sleep(0.3)
    args = ["pgrep", "-fl", pattern] if user is None else ["pgrep", "-u", user, "-fl", pattern]
    return subprocess.run(args, capture_output=True, text=True).stdout.strip()


def test_a_timed_out_command_and_its_children_are_gone():
    marker = _marker()
    # sh forks sleep as a child: killing only sh would orphan the sleep.
    command = ["sh", "-c", f"sleep {marker}; true"]

    _timed_out_promptly(command)

    assert _still_running(f"sleep {marker}") == ""


def test_a_command_that_finishes_returns_its_result():
    completed = run_bounded(["sh", "-c", "echo out; echo err >&2; exit 3"], cwd="/tmp", env=None, timeout=10)

    assert (completed.returncode, completed.stdout, completed.stderr) == (3, "out\n", "err\n")


def _agent_isolation():
    from factory.isolation.unix_user import UnixUserIsolation
    try:
        return UnixUserIsolation()
    except RuntimeError as exc:
        pytest.skip(f"unix_user isolation unavailable here: {exc}")


def test_a_timed_out_agent_user_command_is_gone_across_sudo():
    isolation = _agent_isolation()
    marker = _marker()
    if subprocess.run(isolation.wrap_command(["true"]), capture_output=True).returncode != 0:
        pytest.skip(f"cannot run commands as {isolation._user} via passwordless sudo here")

    _timed_out_promptly(isolation.wrap_command(["sleep", marker]))

    assert _still_running(f"sleep {marker}", user=isolation._user) == ""


def test_an_exception_mid_run_stops_the_group_and_propagates():
    """As subprocess.run does: an interrupt while waiting (Ctrl-C, a
    cancellation) must not leave the child running."""
    import signal

    marker = _marker()

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGALRM, interrupt)
    signal.setitimer(signal.ITIMER_REAL, 0.5)
    try:
        with pytest.raises(KeyboardInterrupt):
            run_bounded(["sh", "-c", f"sleep {marker}; true"], cwd="/tmp", env=None, timeout=30)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)

    assert _still_running(f"sleep {marker}") == ""


def _kill_leftover(marker: str) -> None:
    subprocess.run(["pkill", "-f", f"sleep {marker}"], capture_output=True)


@pytest.mark.parametrize("failure", ["ignored", "refused"])
def test_a_group_that_cannot_be_stopped_is_logged_not_silent(monkeypatch, caplog, failure):
    import os

    from factory.isolation import bounded_run

    real_killpg = os.killpg

    def killpg_that_fails(pgid, sig):
        if sig == 0:
            return real_killpg(pgid, sig)  # the liveness probe stays real
        if failure == "refused":
            raise PermissionError(1, "Operation not permitted")
        # "ignored": the signal never lands, as across a uid boundary

    monkeypatch.setattr(bounded_run, "_GRACE_S", 0.2)
    monkeypatch.setattr(bounded_run.os, "killpg", killpg_that_fails)
    marker = _marker()
    command = ["sh", "-c", f"sleep {marker}; true"]
    try:
        with caplog.at_level("WARNING", logger="factory.isolation.bounded_run"), \
                pytest.raises(subprocess.TimeoutExpired):
            run_bounded(command, cwd="/tmp", env=None, timeout=0.5)
    finally:
        monkeypatch.undo()
        _kill_leftover(marker)

    [warning] = caplog.records
    assert warning.levelname == "WARNING"
    assert warning.command == command
    assert warning.pid == warning.pgid and isinstance(warning.pid, int)
    assert ("Operation not permitted" in warning.reason) == (failure == "refused")
