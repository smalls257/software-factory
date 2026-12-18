"""Check a TypeScript project: install, typecheck, run the tests, require at least one test.

Violation prevented: Silent Fallback. The old gate skipped the test step when
`package.json` had no test script and then reported a pass. Here a missing test
script is a failed `test` step, and every probe goes through `exec_fn` so nothing
depends on the worker's disk.
"""

from __future__ import annotations

import re
from typing import Any

from factory.action_descriptor import ActionDescriptor
from factory.checks import (
    CheckOutcome, CheckReport, CheckStep, ExecFn, StepResult, conclude, could_not_run,
    file_exists, run_steps, sandbox_exec_for, to_state_patch, tool_version,
)
from factory.checks.reporting import publish_check_verdict, summarize_tests
from factory.observability import observe_span

CHECK_NAME = "check_typescript"
TEST_SCRIPT_PROBE_SECONDS = 30
# The lockfile says which package manager the project was resolved with; another one resolves differently.
INSTALL_BY_LOCKFILE = {
    "pnpm-lock.yaml": ("pnpm", "install", "--frozen-lockfile"),
    "yarn.lock": ("yarn", "install", "--frozen-lockfile"),
    "package-lock.json": ("npm", "ci"),
}
INSTALL_WITHOUT_LOCKFILE = ("npm", "install")
READ_TEST_SCRIPT = ("node", "-e", "process.stdout.write(require('./package.json').scripts?.test ?? '')")
_VITEST_OR_JEST = re.compile(r"^\s*Tests:?\s+(.*)$", re.MULTILINE)
_PASSED_OR_FAILED = re.compile(r"(\d+) (?:passed|failed)\b")
_NODE_TEST = re.compile(r"^\s*(?:#|ℹ)\s+tests\s+(\d+)", re.MULTILINE)
_MOCHA = re.compile(r"(\d+) (?:passing|failing)\b")

ACTION = ActionDescriptor(
    name=CHECK_NAME,
    version=1,
    title="Check TypeScript project",
    description=(
        "Installs a TypeScript project, typechecks it and runs its tests inside the sandbox, and "
        "reports passed, failed or could_not_run. A project with no test script, or whose tests "
        "count as zero, is failed. "
        "Use when a TypeScript change needs a deterministic verdict before review. "
        "Do not use for other stacks or for lint (version 1 has none)."
    ),
    node_type="gate",
    entry="check_typescript_node",
    reads=("workspace", "container_id"),
    writes=("check_outcome", "check_report", "gate_passed", "error", "error_category", "test_summary"),
    tags=("check", "typescript"),
    gate_policy="fail_closed",
)


def check_typescript_node(state: Any) -> dict[str, Any]:
    with observe_span(CHECK_NAME, "span"):
        report = run_typescript_check(sandbox_exec_for(state))
        publish_check_verdict(report)
        return {**to_state_patch(report), "test_summary": summarize_tests(report)}


def run_typescript_check(exec_fn: ExecFn) -> CheckReport:
    if not file_exists(exec_fn, "package.json"):
        return could_not_run(CHECK_NAME, "no package.json in the workspace")
    if not file_exists(exec_fn, "tsconfig.json"):
        return could_not_run(CHECK_NAME, "no tsconfig.json in the workspace, so there is nothing to typecheck")
    install = _install_command(exec_fn)
    versions = _tool_versions(exec_fn, install[0])
    has_tests = _declares_test_script(exec_fn)
    steps = run_steps(_steps(install, has_tests), exec_fn)
    return conclude(CHECK_NAME, _with_missing_test_script(steps, has_tests, install[0]), versions)


def _install_command(exec_fn: ExecFn) -> tuple[str, ...]:
    lockfile = next((name for name in INSTALL_BY_LOCKFILE if file_exists(exec_fn, name)), None)
    return INSTALL_BY_LOCKFILE[lockfile] if lockfile else INSTALL_WITHOUT_LOCKFILE


def _tool_versions(exec_fn: ExecFn, package_manager: str) -> dict[str, str]:
    found = {tool: tool_version(exec_fn, (tool, "--version")) for tool in ("node", package_manager)}
    return {tool: version for tool, version in found.items() if version}


def _declares_test_script(exec_fn: ExecFn) -> bool:
    # A failed probe (node missing) must not read as "no tests": the install step reports the missing tool.
    result = exec_fn(READ_TEST_SCRIPT, TEST_SCRIPT_PROBE_SECONDS)
    return result.exit_code != 0 or bool(result.stdout.strip())


def _steps(install: tuple[str, ...], has_tests: bool) -> list[CheckStep]:
    steps = [CheckStep("install", install), CheckStep("typecheck", ("npx", "--no-install", "tsc", "--noEmit"))]
    if has_tests:
        steps.append(CheckStep("test", (install[0], "test"), parse_counts=_count_tests, require_counts=("tests",)))
    return steps


def _with_missing_test_script(
    steps: tuple[StepResult, ...], has_tests: bool, package_manager: str,
) -> list[StepResult]:
    ran_cleanly = all(step.outcome is CheckOutcome.PASSED for step in steps)
    if has_tests or not ran_cleanly:
        return list(steps)
    missing = StepResult("test", CheckOutcome.FAILED, (package_manager, "test"), None, {}, "no tests",
                         "package.json has no test script, so no tests were run")
    return [*steps, missing]


def _count_tests(output: str) -> dict[str, int]:
    return {"tests": _vitest_or_jest(output) or _node_test(output) or _mocha(output)}


# Each runner's counts are summed: a workspace project prints one summary per package.
def _vitest_or_jest(output: str) -> int:
    lines = _VITEST_OR_JEST.findall(output)
    return sum(int(n) for line in lines for n in _PASSED_OR_FAILED.findall(line))


def _node_test(output: str) -> int:
    return sum(int(n) for n in _NODE_TEST.findall(output))


def _mocha(output: str) -> int:
    return sum(int(n) for n in _MOCHA.findall(output))
