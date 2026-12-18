"""PID 1 of the context-service container: reaps orphans and keeps the container environment unreadable.

Violation prevented: Infected Core. `init: true` made docker-init PID 1, and docker-init is dumpable and holds
the whole container environment (database URL, API keys). A stdio MCP child of the same uid could read
/proc/1/environ even though the service itself was marked non-dumpable (F-06), so the service marked
non-dumpable was not the process that held the secrets. This init marks itself non-dumpable first; its own
exec'd child resets the flag, so the service is unaffected and hides itself again before each spawn.
"""
from __future__ import annotations

import ctypes
import os
import signal
import sys
from collections.abc import Sequence

from .mcp_stdio_policy import hide_service_secrets_from_children

_PR_SET_CHILD_SUBREAPER = 36
_FORWARDED = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT)


def run_as_init(argv: Sequence[str]) -> int:
    """Runs argv as the one real child, forwards stop signals to it, reaps every orphan, returns its exit code."""
    hide_service_secrets_from_children()
    _claim_orphans()
    child = os.posix_spawnp(argv[0], list(argv), os.environ)
    for signum in _FORWARDED:
        signal.signal(signum, lambda received, _frame: os.kill(child, received))
    return _reap_until_exit_of(child)


def _claim_orphans() -> None:
    """A no-op as PID 1 (which already adopts orphans); makes the same code reap them when run unprivileged."""
    if sys.platform.startswith("linux"):
        ctypes.CDLL(None, use_errno=True).prctl(_PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)


def _reap_until_exit_of(child: int) -> int:
    while True:
        pid, status = os.wait()
        if pid == child:
            return os.waitstatus_to_exitcode(status) % 256


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: python -m src.container_init <command> [args...]")
    sys.exit(run_as_init(sys.argv[1:]))
