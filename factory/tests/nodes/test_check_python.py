"""check_python over a fake exec: every outcome, and that nothing is installed when nothing was found."""

from __future__ import annotations

import subprocess
import sys

from factory.checks import ExecResult, could_not_run, reporting
from factory.nodes.check_python import ACTION, COMPILE_OWN_SOURCES, DECLARES_A_PACKAGE, run_python_check

PYTEST = ("python", "-m", "pytest", "-q")


class FakeSandbox:
    def __init__(self, missing_files=(), by_command=None):
        self.missing_files = set(missing_files)
        self.by_command = by_command or {}
        self.commands: list[tuple[str, ...]] = []

    def __call__(self, command, timeout_seconds):
        self.commands.append(command)
        if command[:2] == ("test", "-e"):
            return ExecResult(1 if command[2] in self.missing_files else 0, "", "")
        return self.by_command.get(command, ExecResult(0, "", ""))


def pytest_prints(text, exit_code=0):
    return {PYTEST: ExecResult(exit_code, text, "")}


def test_no_project_files_is_could_not_run_and_nothing_is_installed():
    sandbox = FakeSandbox(missing_files=("pyproject.toml", "setup.py", "requirements.txt"))
    report = run_python_check(sandbox)
    assert report.outcome.value == "could_not_run"
    assert report.reason == "no Python project found in the workspace"
    assert not any("pip" in command for command in sandbox.commands)


def test_all_steps_passing_reports_three_steps_and_the_python_version():
    sandbox = FakeSandbox(missing_files=("requirements.txt",), by_command={
        ("python", "--version"): ExecResult(0, "Python 3.12.1\n", ""),
        **pytest_prints("...\n3 passed in 0.02s\n"),
    })
    report = run_python_check(sandbox)
    assert report.outcome.value == "passed"
    assert [step.name for step in report.steps] == ["install", "compile", "test"]
    assert report.tool_versions["python"] == "Python 3.12.1"


def test_pytest_exit_5_is_failed_with_summary_no_tests():
    report = run_python_check(FakeSandbox(by_command=pytest_prints("no tests ran in 0.01s\n", exit_code=5)))
    assert (report.outcome.value, report.reason) == ("failed", "no tests")


def test_pytest_exit_0_that_ran_nothing_is_still_failed():
    report = run_python_check(FakeSandbox(by_command=pytest_prints("1 skipped in 0.01s\n")))
    assert (report.outcome.value, report.reason) == ("failed", "no tests")


def test_failing_tests_patch_error_starts_with_the_check_name():
    from factory.checks import to_state_patch
    report = run_python_check(FakeSandbox(by_command=pytest_prints("1 failed, 2 passed in 0.1s\n", exit_code=1)))
    patch = to_state_patch(report)
    assert report.outcome.value == "failed"
    assert patch["error"].startswith("check_python failed:")


def test_python_exit_127_is_could_not_run_in_the_infra_category():
    from factory.checks import to_state_patch
    sandbox = FakeSandbox(missing_files=("requirements.txt",),
                          by_command={("python", "-m", "pip", "install", "-e", "."): ExecResult(127, "", "")})
    patch = to_state_patch(run_python_check(sandbox))
    assert (patch["check_outcome"], patch["error_category"]) == ("could_not_run", "infra")


def test_requirements_only_project_installs_from_requirements():
    sandbox = FakeSandbox(missing_files=("pyproject.toml", "setup.py"), by_command=pytest_prints("1 passed\n"))
    run_python_check(sandbox)
    assert ("python", "-m", "pip", "install", "-r", "requirements.txt") in sandbox.commands


def test_requirements_and_package_are_both_installed_when_both_exist():
    sandbox = FakeSandbox(by_command=pytest_prints("1 passed\n"))
    report = run_python_check(sandbox)
    assert [step.name for step in report.steps] == ["install_requirements", "install", "compile", "test"]


def test_a_pyproject_that_only_configures_tools_is_not_installed():
    sandbox = FakeSandbox(missing_files=("setup.py", "requirements.txt"),
                          by_command={DECLARES_A_PACKAGE: ExecResult(1, "", ""), **pytest_prints("1 passed\n")})
    report = run_python_check(sandbox)
    assert [step.name for step in report.steps] == ["compile", "test"]


def test_compile_skips_installed_packages_but_not_project_files(tmp_path):
    vendored = tmp_path / ".venv" / "lib" / "broken.py"
    vendored.parent.mkdir(parents=True)
    vendored.write_text("def (:\n")
    command = [sys.executable, *COMPILE_OWN_SOURCES[1:]]
    assert subprocess.run(command, cwd=tmp_path).returncode == 0
    (tmp_path / "mine.py").write_text("def (:\n")
    assert subprocess.run(command, cwd=tmp_path).returncode != 0


def test_a_check_that_could_not_run_is_logged_but_not_scored(monkeypatch, caplog):
    scores = []
    monkeypatch.setattr(reporting, "emit_gate_scores", lambda *, passed: scores.append(passed))
    reporting.publish_check_verdict(could_not_run("check_python", "no tool"))
    assert scores == [] and "could_not_run: no tool" in caplog.text
    failed = run_python_check(FakeSandbox(by_command=pytest_prints("1 failed\n", exit_code=1)))
    reporting.publish_check_verdict(failed)
    assert scores == [False]


def test_no_patch_carries_the_infra_failure_flag():
    from factory.checks import to_state_patch
    for text, code in (("1 passed\n", 0), ("no tests ran\n", 5)):
        patch = to_state_patch(run_python_check(FakeSandbox(by_command=pytest_prints(text, code))))
        assert "gate_infra_failure" not in patch


def test_action_is_a_fail_closed_gate_at_version_1():
    assert (ACTION.version, ACTION.node_type, ACTION.gate_policy) == (1, "gate", "fail_closed")
    assert "test_summary" in ACTION.writes
