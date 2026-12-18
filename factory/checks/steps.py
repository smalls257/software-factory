"""Run check steps through an injected exec function.

Violation prevented: Infected Core. Step logic is a pure function over `exec_fn`,
so it never reads the worker's disk and is testable without a sandbox.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from factory.checks.contract import CheckOutcome, StepResult

OUTPUT_TAIL_CHARS = 4000
TOOL_MISSING_EXIT_CODES = (126, 127)
TIMEOUT_EXIT_CODE = 124
VERSION_PROBE_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False


ExecFn = Callable[[tuple[str, ...], int], ExecResult]


@dataclass(frozen=True)
class CheckStep:
    name: str
    command: tuple[str, ...]
    timeout_seconds: int = 600
    parse_counts: Callable[[str], dict[str, int]] | None = None
    require_counts: tuple[str, ...] = ()


def run_steps(steps: Sequence[CheckStep], exec_fn: ExecFn) -> tuple[StepResult, ...]:
    results: list[StepResult] = []
    for step in steps:
        result = _run_step(step, exec_fn)
        results.append(result)
        if result.outcome is not CheckOutcome.PASSED:
            break
    return tuple(results)


def file_exists(exec_fn: ExecFn, path: str) -> bool:
    return exec_fn(("test", "-e", path), VERSION_PROBE_TIMEOUT_SECONDS).exit_code == 0


def tool_version(exec_fn: ExecFn, command: tuple[str, ...]) -> str | None:
    result = exec_fn(command, VERSION_PROBE_TIMEOUT_SECONDS)
    if result.exit_code != 0 or result.timed_out:
        return None
    lines = (result.stdout or result.stderr).strip().splitlines()
    return lines[0].strip() if lines else None


def _run_step(step: CheckStep, exec_fn: ExecFn) -> StepResult:
    result = exec_fn(step.command, step.timeout_seconds)
    combined = result.stdout + result.stderr
    counts = step.parse_counts(combined) if step.parse_counts else {}
    outcome, summary = _classify(step, result, counts)
    return StepResult(step.name, outcome, step.command, result.exit_code, counts,
                      summary, combined[-OUTPUT_TAIL_CHARS:])


def _classify(step: CheckStep, result: ExecResult, counts: dict[str, int]) -> tuple[CheckOutcome, str]:
    if result.timed_out or result.exit_code == TIMEOUT_EXIT_CODE:
        return CheckOutcome.COULD_NOT_RUN, f"{step.name} timed out after {step.timeout_seconds}s"
    if result.exit_code in TOOL_MISSING_EXIT_CODES:
        return CheckOutcome.COULD_NOT_RUN, f"{step.name} tool not available (exit {result.exit_code})"
    if result.exit_code != 0:
        return CheckOutcome.FAILED, f"{step.name} exited {result.exit_code}"
    empty = next((key for key in step.require_counts if counts.get(key, 0) <= 0), None)
    if empty is not None:
        return CheckOutcome.FAILED, f"no {empty}"
    return CheckOutcome.PASSED, f"{step.name} passed"
