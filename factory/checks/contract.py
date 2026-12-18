"""Three-outcome report every check_* action uses.

Violation prevented: Silent Fallback. A check that ran nothing must never read
as a pass, so PASSED is only reachable through at least one passed step.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Sequence


class CheckOutcome(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    COULD_NOT_RUN = "could_not_run"


@dataclass(frozen=True)
class StepResult:
    name: str
    outcome: CheckOutcome
    command: tuple[str, ...]
    exit_code: int | None
    counts: dict[str, int]
    summary: str
    output_tail: str


@dataclass(frozen=True)
class CheckReport:
    check: str
    outcome: CheckOutcome
    steps: tuple[StepResult, ...]
    tool_versions: dict[str, str]
    reason: str


def conclude(check: str, steps: Sequence[StepResult], tool_versions: dict[str, str]) -> CheckReport:
    if not steps:
        return could_not_run(check, "no checks ran", tool_versions=tool_versions)
    for outcome in (CheckOutcome.COULD_NOT_RUN, CheckOutcome.FAILED):
        first = _first_step_with(steps, outcome)
        if first is not None:
            return CheckReport(check, outcome, tuple(steps), dict(tool_versions), first.summary)
    return CheckReport(check, CheckOutcome.PASSED, tuple(steps), dict(tool_versions),
                       f"{len(steps)} steps passed")


def could_not_run(
    check: str,
    reason: str,
    steps: Sequence[StepResult] = (),
    tool_versions: dict[str, str] | None = None,
) -> CheckReport:
    return CheckReport(check, CheckOutcome.COULD_NOT_RUN, tuple(steps), dict(tool_versions or {}), reason)


def to_state_patch(report: CheckReport) -> dict:
    # gate_infra_failure is never set: it makes the graph look for an escalation
    # edge the DSL cannot author, and the run would end unrouted.
    patch = {
        "check_outcome": report.outcome.value,
        "gate_passed": report.outcome is CheckOutcome.PASSED,
        "check_report": _report_as_dict(report),
    }
    patch.update(_error_fields(report))
    return patch


def _first_step_with(steps: Sequence[StepResult], outcome: CheckOutcome) -> StepResult | None:
    return next((step for step in steps if step.outcome is outcome), None)


def _error_fields(report: CheckReport) -> dict:
    if report.outcome is CheckOutcome.PASSED:
        return {"error": None}
    if report.outcome is CheckOutcome.FAILED:
        return {"error": f"{report.check} failed: {report.reason}"}
    return {"error": f"COULD_NOT_RUN {report.check}: {report.reason}", "error_category": "infra"}


def _report_as_dict(report: CheckReport) -> dict:
    return {
        "check": report.check,
        "outcome": report.outcome.value,
        "reason": report.reason,
        "tool_versions": dict(report.tool_versions),
        "steps": [_step_as_dict(step) for step in report.steps],
    }


def _step_as_dict(step: StepResult) -> dict:
    as_dict = asdict(step)
    as_dict["outcome"] = step.outcome.value
    as_dict["command"] = list(step.command)
    return as_dict
