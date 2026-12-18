"""Check a Go project: download modules, build, vet, run the tests, require at least one test.

Violation prevented: Silent Fallback. The old gate read `go.mod` from the worker's disk,
raised on a missing workspace and counted `ok` lines as its test summary, so a module
with no test files passed. Here every probe goes through `exec_fn`, a missing `go.mod`
is `could_not_run`, and a run that finished zero tests is a failure.
"""

from __future__ import annotations

import re
from typing import Any

from factory.action_descriptor import ActionDescriptor
from factory.checks import (
    CheckReport, CheckStep, ExecFn, conclude, could_not_run,
    file_exists, run_steps, sandbox_exec_for, to_state_patch, tool_version,
)
from factory.checks.reporting import publish_check_verdict, summarize_tests
from factory.observability import observe_span

CHECK_NAME = "check_go"
_FINISHED = re.compile(r'"Action":\s*"(pass|fail|skip)"')
_TEST_NAME = re.compile(r'"Test":\s*"([^"]+)"')
_PACKAGE = re.compile(r'"Package":\s*"([^"]+)"')

ACTION = ActionDescriptor(
    name=CHECK_NAME,
    version=1,
    title="Check Go project",
    description=(
        "Downloads the modules of a Go project, builds it, vets it and runs go test inside the "
        "sandbox, and reports passed, failed or could_not_run. A run that finishes no tests is failed. "
        "Use when a Go change needs a deterministic verdict before review. "
        "Do not use for other stacks or for lint beyond go vet (version 1 has none)."
    ),
    node_type="gate",
    entry="check_go_node",
    reads=("workspace", "container_id"),
    writes=("check_outcome", "check_report", "gate_passed", "error", "error_category", "test_summary"),
    tags=("check", "go"),
    gate_policy="fail_closed",
)


def check_go_node(state: Any) -> dict[str, Any]:
    with observe_span(CHECK_NAME, "span"):
        report = run_go_check(sandbox_exec_for(state))
        publish_check_verdict(report)
        return {**to_state_patch(report), "test_summary": summarize_tests(report)}


def run_go_check(exec_fn: ExecFn) -> CheckReport:
    if not file_exists(exec_fn, "go.mod"):
        return could_not_run(CHECK_NAME, "no go.mod in the workspace")
    versions = _tool_versions(exec_fn)
    steps = run_steps(_STEPS, exec_fn)
    return conclude(CHECK_NAME, steps, versions)


def _tool_versions(exec_fn: ExecFn) -> dict[str, str]:
    version = tool_version(exec_fn, ("go", "version"))
    return {"go": version} if version else {}


def _count_tests(output: str) -> dict[str, int]:
    events = _test_events(output)
    # go reports a parent test and each of its subtests as separate events. A parent that
    # only groups subtests is not a test of its own, even when every subtest was skipped,
    # so counting it would invent a test in a package that ran none.
    parents = {(package, name.rsplit("/", 1)[0]) for package, name in events if "/" in name}
    ran = [test for test, action in events.items() if action != "skip" and test not in parents]
    return {"tests": len(ran)}


def _test_events(output: str) -> dict[tuple[str, str], str]:
    """Last pass, fail or skip event per (package, test)."""
    events = {}
    for line in output.splitlines():
        name, package, action = _TEST_NAME.search(line), _PACKAGE.search(line), _FINISHED.search(line)
        if name and action:
            events[(package.group(1) if package else "", name.group(1))] = action.group(1)
    return events


# Defined after _count_tests because the step holds a reference to it.
_STEPS = (
    CheckStep("download", ("go", "mod", "download")),
    CheckStep("build", ("go", "build", "./...")),
    CheckStep("vet", ("go", "vet", "./...")),
    CheckStep("test", ("go", "test", "-json", "./..."), parse_counts=_count_tests, require_counts=("tests",)),
)
