"""check_typescript over a fake exec: outcomes, test-script handling and the test-count formats."""

from __future__ import annotations

import pytest

from factory.checks import ExecResult, to_state_patch
from factory.nodes.check_typescript import ACTION, READ_TEST_SCRIPT, _count_tests, run_typescript_check

NPM_TEST = ("npm", "test")
NO_OTHER_LOCKFILES = ("pnpm-lock.yaml", "yarn.lock")


class FakeSandbox:
    def __init__(self, missing_files=NO_OTHER_LOCKFILES, test_script="node --test", by_command=None):
        self.missing_files = set(missing_files)
        self.by_command = {READ_TEST_SCRIPT: ExecResult(0, test_script, ""), **(by_command or {})}
        self.commands: list[tuple[str, ...]] = []

    def __call__(self, command, timeout_seconds):
        self.commands.append(command)
        if command[:2] == ("test", "-e"):
            return ExecResult(1 if command[2] in self.missing_files else 0, "", "")
        return self.by_command.get(command, ExecResult(0, "", ""))


def npm_test_prints(text, exit_code=0):
    return {NPM_TEST: ExecResult(exit_code, text, "")}


def test_no_package_json_is_could_not_run_and_nothing_is_installed():
    sandbox = FakeSandbox(missing_files=("package.json",))
    report = run_typescript_check(sandbox)
    assert (report.outcome.value, report.reason) == ("could_not_run", "no package.json in the workspace")
    assert not any(command[:1] == ("npm",) for command in sandbox.commands)


def test_passing_run_has_three_steps_and_both_tool_versions():
    sandbox = FakeSandbox(by_command={
        ("node", "--version"): ExecResult(0, "v22.1.0\n", ""),
        ("npm", "--version"): ExecResult(0, "10.0.0\n", ""),
        **npm_test_prints("# tests 3\n"),
    })
    report = run_typescript_check(sandbox)
    assert report.outcome.value == "passed"
    assert [step.name for step in report.steps] == ["install", "typecheck", "test"]
    assert set(report.tool_versions) == {"node", "npm"}


def test_empty_test_script_is_failed_no_tests_and_npm_test_never_runs():
    sandbox = FakeSandbox(test_script="")
    report = run_typescript_check(sandbox)
    assert (report.outcome.value, report.reason) == ("failed", "no tests")
    assert NPM_TEST not in sandbox.commands


def test_failed_typecheck_is_reported_without_a_bogus_missing_tests_step():
    sandbox = FakeSandbox(test_script="", by_command={("npx", "--no-install", "tsc", "--noEmit"): ExecResult(2, "", "")})
    report = run_typescript_check(sandbox)
    assert [step.name for step in report.steps] == ["install", "typecheck"]
    assert report.reason == "typecheck exited 2"


def test_lockfile_selects_npm_ci_and_its_absence_selects_npm_install():
    with_lock, without = FakeSandbox(), FakeSandbox(missing_files=(*NO_OTHER_LOCKFILES, "package-lock.json"))
    run_typescript_check(with_lock)
    run_typescript_check(without)
    assert ("npm", "ci") in with_lock.commands and ("npm", "install") in without.commands


@pytest.mark.parametrize("lockfile,manager", [("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn")])
def test_the_lockfile_chooses_the_package_manager_for_install_and_tests(lockfile, manager):
    others = {"pnpm-lock.yaml", "yarn.lock", "package-lock.json"} - {lockfile}
    sandbox = FakeSandbox(missing_files=others, by_command={(manager, "test"): ExecResult(0, "# tests 1\n", "")})
    assert run_typescript_check(sandbox).outcome.value == "passed"
    assert (manager, "install", "--frozen-lockfile") in sandbox.commands
    assert not any(command[0] == "npm" for command in sandbox.commands)


def test_no_tsconfig_is_could_not_run_not_the_coders_failure():
    report = run_typescript_check(FakeSandbox(missing_files=("tsconfig.json",)))
    assert report.outcome.value == "could_not_run"
    assert "tsconfig.json" in report.reason


def test_node_missing_is_could_not_run_not_no_tests():
    sandbox = FakeSandbox(by_command={READ_TEST_SCRIPT: ExecResult(127, "", ""), ("npm", "ci"): ExecResult(127, "", "")})
    patch = to_state_patch(run_typescript_check(sandbox))
    assert (patch["check_outcome"], patch["error_category"]) == ("could_not_run", "infra")


def test_failing_tests_patch_error_starts_with_the_check_name():
    patch = to_state_patch(run_typescript_check(FakeSandbox(by_command=npm_test_prints("# tests 2\n", 1))))
    assert patch["error"].startswith("check_typescript failed:")
    assert "gate_infra_failure" not in patch


@pytest.mark.parametrize("output", [
    "Tests  3 passed (3)",
    "Tests  1 failed | 2 passed (3)",
    "Tests:       3 passed, 3 total",
    "# tests 3\n# pass 3",
    "ℹ tests 3\nℹ pass 3",
    "  3 passing (5ms)",
    "Tests  1 passed (1)\nTests  2 passed (2)",
])
def test_each_runner_summary_counts_three_tests(output):
    assert _count_tests(output) == {"tests": 3}


def test_unknown_runner_output_counts_zero_so_the_contract_fails_it():
    assert _count_tests("all good, trust me") == {"tests": 0}


def test_action_is_a_fail_closed_gate_at_version_1():
    assert (ACTION.version, ACTION.node_type, ACTION.gate_policy) == (1, "gate", "fail_closed")
