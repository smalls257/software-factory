"""Check a .NET project: restore, build, format, run the tests, require at least one test.

Violation prevented: Silent Fallback. The old gate found nothing to judge by
checking a path on the worker's disk, raised when the workspace was missing, and a
test run that found no tests still passed. Here every probe goes through `exec_fn`,
a workspace with no solution or project file is `could_not_run`, and zero tests is a failure.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from factory.action_descriptor import ActionDescriptor
from factory.checks import (
    CheckOutcome, CheckReport, CheckStep, ExecFn, StepResult, conclude, could_not_run,
    file_exists, run_steps, sandbox_exec_for, to_state_patch, tool_version,
)
from factory.checks.reporting import publish_check_verdict, summarize_tests
from factory.checks.steps import VERSION_PROBE_TIMEOUT_SECONDS
from factory.nodes.deploy_smoke import run_deploy_smoke
from factory.observability import observe_span

logger = logging.getLogger(__name__)
CHECK_NAME = "check_dotnet"
FIND_PROJECT = ("sh", "-c", "ls *.sln *.slnx *.csproj */*.csproj 2>/dev/null | head -1")
# Stale bin/ and obj/ from an earlier attempt can be unwritable by the next one. Only folders
# beside a project file go, so a repository's own bin/ scripts directory is never touched.
# Best effort: a failed cleanup must not fail the check, the build reports any real problem.
CLEAN_BUILD_OUTPUT = ("sh", "-c", "find . -maxdepth 4 -name '*.csproj' -execdir rm -rf bin obj ';'; exit 0")
# dotnet format rewrites whitespace first so a model's formatting quirks do not fail the check;
# the verify pass then reports whatever it could not fix.
FORMAT_THEN_VERIFY = ("sh", "-c", "dotnet format >/dev/null 2>&1; dotnet format --verify-no-changes")
_TEST_SUMMARY_LINE = re.compile(r"(?:Passed|Failed)!\s+-\s+Failed:\s*(\d+),\s*Passed:\s*(\d+)")

ACTION = ActionDescriptor(
    name=CHECK_NAME,
    version=1,
    title="Check .NET project",
    description=(
        "Restores a .NET project, builds it, verifies its formatting and runs dotnet test inside "
        "the sandbox, then smoke-tests the Dockerfile when the repository has one. Reports passed, "
        "failed or could_not_run. A workspace with no solution or project file is could_not_run and "
        "a run with no tests is failed. "
        "Use when a .NET change needs a deterministic verdict before review. "
        "Do not use for other stacks."
    ),
    node_type="gate",
    entry="check_dotnet_node",
    reads=("workspace", "container_id"),
    writes=("check_outcome", "check_report", "gate_passed", "error", "error_category", "test_summary"),
    tags=("check", "dotnet"),
    gate_policy="fail_closed",
)


def check_dotnet_node(state: Any) -> dict[str, Any]:
    with observe_span(CHECK_NAME, "span"):
        exec_fn = sandbox_exec_for(state)
        report = _with_deploy_smoke(run_dotnet_check(exec_fn), state, exec_fn)
        publish_check_verdict(report)
        return {**to_state_patch(report), "test_summary": summarize_tests(report)}


def run_dotnet_check(exec_fn: ExecFn) -> CheckReport:
    if not _has_project_file(exec_fn):
        return could_not_run(CHECK_NAME, "no .sln or .csproj file in the workspace")
    versions = _tool_versions(exec_fn)
    return conclude(CHECK_NAME, run_steps(_STEPS, exec_fn), versions)


def _has_project_file(exec_fn: ExecFn) -> bool:
    return bool(exec_fn(FIND_PROJECT, VERSION_PROBE_TIMEOUT_SECONDS).stdout.strip())


def _tool_versions(exec_fn: ExecFn) -> dict[str, str]:
    version = tool_version(exec_fn, ("dotnet", "--version"))
    return {"dotnet": version} if version else {}


def _count_tests(output: str) -> dict[str, int]:
    # One summary line per test project, so a solution's counts are summed.
    return {"tests": sum(int(failed) + int(passed) for failed, passed in _TEST_SUMMARY_LINE.findall(output))}


# Defined after _count_tests because the step holds a reference to it.
_STEPS = (
    CheckStep("clean", CLEAN_BUILD_OUTPUT),
    CheckStep("restore", ("dotnet", "restore")),
    CheckStep("build", ("dotnet", "build", "--no-restore")),
    CheckStep("format", FORMAT_THEN_VERIFY),
    CheckStep("test", ("dotnet", "test", "--no-build"), parse_counts=_count_tests, require_counts=("tests",)),
)


def _with_deploy_smoke(report: CheckReport, state: Any, exec_fn: ExecFn) -> CheckReport:
    """A green build does not prove the app starts, so a Dockerfile is built and probed before review."""
    if report.outcome is not CheckOutcome.PASSED:
        return report
    smoke = _deploy_smoke_step(state, exec_fn)
    return report if smoke is None else conclude(CHECK_NAME, [*report.steps, smoke], report.tool_versions)


def _deploy_smoke_step(state: Any, exec_fn: ExecFn) -> StepResult | None:
    try:
        outcome = run_deploy_smoke(
            workspace=state.workspace, container_id=state.container_id,
            run_id=str(state.get("run_id") or state.get("task_id") or "smoke"),
            dockerfile_present=file_exists(exec_fn, "Dockerfile"),
        )
    except Exception as exc:
        logger.error("deploy smoke harness error: %s", exc, exc_info=True)
        return _smoke_step(CheckOutcome.COULD_NOT_RUN, f"deploy smoke harness error: {exc}")
    # A skip (no Dockerfile, smoke disabled, no docker daemon) says nothing either way.
    return None if outcome.skipped else _smoke_step(
        CheckOutcome.PASSED if outcome.ok else CheckOutcome.FAILED, outcome.detail)


def _smoke_step(outcome: CheckOutcome, detail: str) -> StepResult:
    return StepResult("deploy_smoke", outcome, ("deploy_smoke",), None, {}, detail, detail)
