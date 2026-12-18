"""Check a Python project: install, compile, run the tests, require at least one test.

Violation prevented: Silent Fallback. The old gate passed when it found nothing to
run, and it looked for project files on the worker's disk. Here every probe goes
through `exec_fn`, and a run with no tests is a failure, never a pass.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any

from factory.action_descriptor import ActionDescriptor
from factory.checks import (
    CheckReport, CheckStep, ExecFn, StepResult, conclude, could_not_run,
    file_exists, run_steps, sandbox_exec_for, to_state_patch, tool_version,
)
from factory.checks.reporting import publish_check_verdict, summarize_tests
from factory.checks.steps import VERSION_PROBE_TIMEOUT_SECONDS
from factory.observability import observe_span

CHECK_NAME = "check_python"
PYTEST_NO_TESTS_COLLECTED = 5
GREP_NO_MATCH = 1
PROJECT_MARKERS = ("pyproject.toml", "setup.py", "requirements.txt")
DECLARES_A_PACKAGE = ("grep", "-qE", r"^\[(project|build-system)\]", "pyproject.toml")
# Installed packages ship files that do not compile on every Python version; only the project's own count.
COMPILE_OWN_SOURCES = ("python", "-m", "compileall", "-q", "-x", r"/(\.venv|venv|node_modules|\.git)/", ".")
_PIP_INSTALL = ("python", "-m", "pip", "install")
_COUNTED_OUTCOMES = re.compile(r"(\d+) (?:passed|failed|errors?)\b")

ACTION = ActionDescriptor(
    name=CHECK_NAME,
    version=1,
    title="Check Python project",
    description=(
        "Installs a Python project, compiles it and runs pytest inside the sandbox, and reports "
        "passed, failed or could_not_run. A run with no tests is failed. "
        "Use when a Python change needs a deterministic verdict before review. "
        "Do not use for other stacks or for lint and type checks (version 1 has neither)."
    ),
    node_type="gate",
    entry="check_python_node",
    reads=("workspace", "container_id"),
    writes=("check_outcome", "check_report", "gate_passed", "error", "error_category", "test_summary"),
    tags=("check", "python"),
    gate_policy="fail_closed",
)


def check_python_node(state: Any) -> dict[str, Any]:
    with observe_span(CHECK_NAME, "span"):
        report = run_python_check(sandbox_exec_for(state))
        publish_check_verdict(report)
        return {**to_state_patch(report), "test_summary": summarize_tests(report)}


def run_python_check(exec_fn: ExecFn) -> CheckReport:
    present = [marker for marker in PROJECT_MARKERS if file_exists(exec_fn, marker)]
    if not present:
        return could_not_run(CHECK_NAME, "no Python project found in the workspace")
    versions = _tool_versions(exec_fn)
    steps = run_steps([*_install_steps(present, exec_fn), *_VERIFY_STEPS], exec_fn)
    return conclude(CHECK_NAME, [_name_empty_collection(step) for step in steps], versions)


def _install_steps(present: list[str], exec_fn: ExecFn) -> list[CheckStep]:
    """Projects often keep dependencies in requirements.txt and package metadata beside it; install both."""
    steps = []
    if "requirements.txt" in present:
        steps.append(CheckStep("install_requirements", (*_PIP_INSTALL, "-r", "requirements.txt")))
    if "setup.py" in present or ("pyproject.toml" in present and _is_installable(exec_fn)):
        steps.append(CheckStep("install", (*_PIP_INSTALL, "-e", ".")))
    return steps


def _is_installable(exec_fn: ExecFn) -> bool:
    # A pyproject.toml that only configures tools has no package in it, and pip refuses to install it.
    # Only grep's "no match" means that; any other failure falls through to pip, which reports it.
    return exec_fn(DECLARES_A_PACKAGE, VERSION_PROBE_TIMEOUT_SECONDS).exit_code != GREP_NO_MATCH


def _tool_versions(exec_fn: ExecFn) -> dict[str, str]:
    probes = {"python": ("python", "--version"), "pytest": ("python", "-m", "pytest", "--version")}
    found = {tool: tool_version(exec_fn, command) for tool, command in probes.items()}
    return {tool: version for tool, version in found.items() if version}


def _count_tests(output: str) -> dict[str, int]:
    return {"tests": sum(int(number) for number in _COUNTED_OUTCOMES.findall(output))}


# Defined after _count_tests because the step holds a reference to it.
_VERIFY_STEPS = (
    CheckStep("compile", COMPILE_OWN_SOURCES),
    CheckStep("test", ("python", "-m", "pytest", "-q"), parse_counts=_count_tests, require_counts=("tests",)),
)


def _name_empty_collection(step: StepResult) -> StepResult:
    # pytest exits 5 when it collects nothing; "exited 5" would hide that this is a missing-tests problem.
    if step.name == "test" and step.exit_code == PYTEST_NO_TESTS_COLLECTED:
        return dataclasses.replace(step, summary="no tests")
    return step
