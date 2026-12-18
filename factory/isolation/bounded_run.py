"""Run a local (possibly isolation-wrapped) command with a deadline that
actually stops it.

subprocess.run(timeout=) SIGKILLs only its direct child. Under unix_user
isolation that child is `sudo -u <agent> ... cmd`; sudo cannot relay SIGKILL,
so the agent-user command was orphaned and kept running. Here the command gets
its own session, and on timeout the whole process group gets SIGTERM first --
which sudo relays to the command it runs, and which the worker may send without
a new sudoers rule -- then SIGKILL for anything still alive after a grace period.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import time

logger = logging.getLogger(__name__)

_GRACE_S = 5
_REAP_POLLS = 10  # x 0.1s: let killed members be reaped before declaring a survivor


def run_bounded(
    command: list[str], *, cwd: str, env: dict[str, str] | None, timeout: float,
) -> subprocess.CompletedProcess[str]:
    """Run `command`; on timeout -- or any exception while waiting, as
    subprocess.run does -- stop its process group, then re-raise.

    A group that cannot be stopped is logged at WARNING (an orphan must never
    be silent); the original exception is what propagates.
    """
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               cwd=cwd, env=env, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except BaseException:
        _stop_group(process, command)
        raise
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def _stop_group(process: subprocess.Popen[str], command: list[str]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
        _wait_for_exit(process, _GRACE_S)
        # Always follow with SIGKILL: the direct child exiting says nothing
        # about a straggler in the group that ignored SIGTERM.
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        return  # the whole group is already gone
    except OSError as exc:
        return _warn_unstopped(process, command, f"{type(exc).__name__}: {exc}")
    _wait_for_exit(process, _GRACE_S)
    if _group_alive(process.pid):
        _warn_unstopped(process, command, "process group still alive after SIGKILL")


def _wait_for_exit(process: subprocess.Popen[str], seconds: float) -> None:
    try:
        process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        pass  # the caller escalates or reports; waiting is best effort


def _group_alive(pgid: int) -> bool:
    for _ in range(_REAP_POLLS):
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass  # a member exists under another uid (e.g. the agent user)
        time.sleep(0.1)
    return True


def _warn_unstopped(process: subprocess.Popen[str], command: list[str], reason: str) -> None:
    logger.warning("could not stop a timed-out command's process group; it may still be running",
                   extra={"pid": process.pid, "pgid": process.pid, "command": command, "reason": reason})
