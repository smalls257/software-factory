"""Adapter from the sandbox runner to the check ExecFn.

Violation prevented: Infected Core. Checks see only ExecFn; this is the single
place that knows about run_in_sandbox.
"""
from __future__ import annotations

import subprocess

from factory.checks.steps import ExecFn, ExecResult
from factory.nodes._shared import run_in_sandbox

TIMEOUT_EXIT_CODE = 124
TOOL_MISSING_EXIT_CODE = 127
# sudo exits 1 for a missing tool, the same code as a real failure, which would blame
# the code under test for a broken image. A shell exits 127 in every isolation mode.
_LAUNCHER = ("sh", "-c", 'exec "$@"', "sh")


def sandbox_exec_for(state) -> ExecFn:
    def exec_in_workspace(command: tuple[str, ...], timeout_seconds: int) -> ExecResult:
        try:
            done = run_in_sandbox([*_LAUNCHER, *command], state.workspace, state.container_id, timeout_seconds)
        except subprocess.TimeoutExpired:
            return ExecResult(TIMEOUT_EXIT_CODE, "", "", timed_out=True)
        except FileNotFoundError as missing:
            return ExecResult(TOOL_MISSING_EXIT_CODE, "", str(missing))
        return ExecResult(done.returncode, done.stdout or "", done.stderr or "")

    return exec_in_workspace
