"""Run-scoped output callback, the active-process kill handle, and survivor logging for PI subprocesses."""

from __future__ import annotations

import os
import subprocess
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Callable

import psutil

from factory.agents.backends._pi_logging import logger


# ── Run-scoped callback + kill handle (per-activity, not process-global) ───────
#
# A ContextVar is isolated per concurrent activity without a lock; copy_context() in the activity
# layer snapshots it before the subprocess thread starts, so _execute_pi reads THIS run's callback.

_output_callback_var: ContextVar[Callable[[dict], None] | None] = ContextVar(
    "pi_output_callback", default=None
)


def set_output_callback(cb: Callable[[dict], None] | None) -> None:
    """Register the streaming callback for the current run (activity-scoped)."""
    _output_callback_var.set(cb)


def _current_output_callback() -> Callable[[dict], None] | None:
    return _output_callback_var.get()


@dataclass
class _ActiveProcess:
    """Per-activity handle to the running PI subprocess, for scoped cancellation.

    Installed by the activity coroutine BEFORE its context is copied into the
    subprocess thread. copy_context() shares this object by reference, so the
    thread records the pid and the coroutine (on cancel) reads it — while each
    concurrent activity holds its OWN handle.
    """
    pid: int | None = None
    isolation: object | None = None  # IsolationStrategy | None


_active_process_var: ContextVar["_ActiveProcess | None"] = ContextVar(
    "pi_active_process", default=None
)


def install_active_process_handle() -> "_ActiveProcess":
    """Register a fresh kill handle for the current run and return it."""
    handle = _ActiveProcess()
    _active_process_var.set(handle)
    return handle


def _record_active_process(pid: int | None, isolation) -> None:
    handle = _active_process_var.get()
    if handle is not None:
        handle.pid = pid
        handle.isolation = isolation


def kill_active_process() -> None:
    """Kill the PI subprocess for the current run only (never another run's)."""
    handle = _active_process_var.get()
    if handle is not None and handle.pid is not None:
        _kill_proc_tree(handle.pid, handle.isolation)


def _enumerate_pids(root_pid: int) -> tuple[list[str], list[int]]:
    try:
        children = psutil.Process(root_pid).children(recursive=True)
        pids = [c.pid for c in children] + [root_pid]
        return [str(p) for p in pids], pids
    except psutil.NoSuchProcess:
        return [], []
    except psutil.Error as exc:
        # Tree walk can fail (e.g. AccessDenied, ZombieProcess) — still attempt
        # to kill the root pid. Unknown exceptions propagate so callers see them.
        logger.warning("psutil tree walk failed (pid %d): %s", root_pid, exc)
        return [str(root_pid)], [root_pid]


def _sudo_kill(all_pids: list[str], isolation) -> bool:
    """Kill pids via sudo as the agent user. Returns True if successful, False on any failure."""
    agent_user = isolation._user
    try:
        result = subprocess.run(
            ["sudo", "-u", agent_user, "kill", "-9"] + all_pids,
            capture_output=True, timeout=5,
        )
    except FileNotFoundError:
        # Worker image may not install sudo (NoIsolation deployments). Never raise
        # here — callers fall back to _direct_kill, which owns the processes anyway.
        logger.warning("_sudo_kill: sudo binary not found — falling back to direct kill")
        return False
    return result.returncode == 0


def _direct_kill(int_pids: list[int]) -> tuple[list[int], list[int]]:
    """Kill pids directly as the current OS user. Returns (killed, failed).

    PermissionError means the pid is owned by a different OS user — this call
    cannot have killed it, so it goes in `failed`, never `killed`. Reporting
    it as killed would be a lie the caller has no way to detect (task #28,
    Defect B: a process that survives a kill attempt must never be logged as
    killed — that lie is why orphaned `pi` processes went unnoticed).
    ProcessLookupError means the process was already gone — genuine success.
    """
    import signal
    killed: list[int] = []
    failed: list[int] = []
    for pid in int_pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            killed.append(pid)
            continue
        except PermissionError:
            failed.append(pid)
            continue
        killed.append(pid)
    return killed, failed


def _kill_proc_tree(root_pid: int, isolation=None) -> None:
    """Kill a process tree. Uses sudo only when isolation requires user switching."""
    # Local import mirrors the convention used elsewhere in pi.py — isolation
    # modules aren't imported eagerly at module load.
    from factory.isolation.unix_user import UnixUserIsolation
    all_pids, int_pids = _enumerate_pids(root_pid)
    if not all_pids:
        return
    if isinstance(isolation, UnixUserIsolation) and _sudo_kill(all_pids, isolation):
        logger.info("_kill_proc_tree: killed pids %s via sudo", all_pids)
        return
    killed, failed = _direct_kill(int_pids)
    if failed:
        logger.warning(
            "_kill_proc_tree: could not kill pids %s directly — owned by "
            "another OS user and no working sudo path was available; "
            "these process(es) may still be running", failed,
        )
    if killed:
        logger.info("_kill_proc_tree: killed pids %s directly", killed)
