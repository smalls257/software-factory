"""check_dotnet over a fake exec: every outcome, the deploy smoke step, and no work when nothing was found."""

from __future__ import annotations

from types import SimpleNamespace

from factory.checks import ExecResult, to_state_patch
from factory.nodes import check_dotnet
from factory.nodes.check_dotnet import ACTION, FIND_PROJECT, run_dotnet_check
from factory.nodes.deploy_smoke import SmokeOutcome

DOTNET_TEST = ("dotnet", "test", "--no-build")


class FakeSandbox:
    def __init__(self, project_files="App.csproj\n", by_command=None):
        self.project_files = project_files
        self.by_command = by_command or {}
        self.commands: list[tuple[str, ...]] = []

    def __call__(self, command, timeout_seconds):
        self.commands.append(command)
        if command == FIND_PROJECT:
            return ExecResult(0, self.project_files, "")
        return self.by_command.get(command, ExecResult(0, "", ""))


def dotnet_test_prints(text, exit_code=0):
    return {DOTNET_TEST: ExecResult(exit_code, text, "")}


def summary(failed, passed):
    verdict = "Failed!" if failed else "Passed!"
    return f"{verdict}  - Failed: {failed}, Passed: {passed}, Skipped: 0, Total: {failed + passed}, Duration: 9 ms\n"


def test_no_project_file_is_could_not_run_and_nothing_is_restored():
    sandbox = FakeSandbox(project_files="")
    report = run_dotnet_check(sandbox)
    assert (report.outcome.value, report.reason) == ("could_not_run", "no .sln or .csproj file in the workspace")
    assert not any(command[0] == "dotnet" for command in sandbox.commands)


def test_all_green_with_tests_passes_in_five_steps():
    sandbox = FakeSandbox(by_command={
        ("dotnet", "--version"): ExecResult(0, "9.0.100\n", ""),
        **dotnet_test_prints(summary(0, 3)),
    })
    report = run_dotnet_check(sandbox)
    assert report.outcome.value == "passed"
    assert [step.name for step in report.steps] == ["clean", "restore", "build", "format", "test"]
    assert report.tool_versions == {"dotnet": "9.0.100"}


def test_zero_tests_is_failed_no_tests():
    report = run_dotnet_check(FakeSandbox(by_command=dotnet_test_prints(summary(0, 0))))
    assert (report.outcome.value, report.reason) == ("failed", "no tests")


def test_a_run_that_prints_no_summary_line_is_failed_no_tests():
    report = run_dotnet_check(FakeSandbox(by_command=dotnet_test_prints("No test is available in App.dll\n")))
    assert (report.outcome.value, report.reason) == ("failed", "no tests")


def test_counts_are_summed_over_every_test_project():
    output = summary(0, 3) + summary(0, 4) + summary(1, 2)
    report = run_dotnet_check(FakeSandbox(by_command=dotnet_test_prints(output, exit_code=1)))
    assert report.steps[-1].counts == {"tests": 10}


def test_a_build_error_is_failed_and_stops_before_the_tests():
    sandbox = FakeSandbox(by_command={("dotnet", "build", "--no-restore"): ExecResult(1, "CS0001", "")})
    report = run_dotnet_check(sandbox)
    assert (report.outcome.value, report.steps[-1].name) == ("failed", "build")
    assert DOTNET_TEST not in sandbox.commands


def test_dotnet_exit_127_is_could_not_run_in_the_infra_category():
    sandbox = FakeSandbox(by_command={("dotnet", "restore"): ExecResult(127, "", "")})
    patch = to_state_patch(run_dotnet_check(sandbox))
    assert (patch["check_outcome"], patch["error_category"]) == ("could_not_run", "infra")


def test_a_timeout_is_could_not_run():
    sandbox = FakeSandbox(by_command={("dotnet", "restore"): ExecResult(124, "", "", timed_out=True)})
    assert run_dotnet_check(sandbox).outcome.value == "could_not_run"


def test_no_patch_carries_the_infra_failure_flag():
    for sandbox in (FakeSandbox(project_files=""), FakeSandbox(by_command=dotnet_test_prints(summary(0, 0)))):
        assert "gate_infra_failure" not in to_state_patch(run_dotnet_check(sandbox))


def run_node_with_smoke(monkeypatch, outcome=None, error=None):
    def fake_smoke(**_):
        if error:
            raise error
        return outcome

    state = SimpleNamespace(workspace="/w", container_id="c1", get=lambda key: None)
    monkeypatch.setattr(check_dotnet, "run_deploy_smoke", fake_smoke)
    monkeypatch.setattr(check_dotnet, "sandbox_exec_for", lambda _: FakeSandbox(by_command=dotnet_test_prints(summary(0, 1))))
    monkeypatch.setattr(check_dotnet, "publish_check_verdict", lambda _: None)
    return check_dotnet.check_dotnet_node(state)


def test_a_failed_deploy_smoke_fails_a_green_build(monkeypatch):
    patch = run_node_with_smoke(monkeypatch, SmokeOutcome(ok=False, detail="/health returned 500"))
    assert (patch["check_outcome"], patch["error"]) == ("failed", "check_dotnet failed: /health returned 500")


def test_a_skipped_deploy_smoke_leaves_the_verdict_alone(monkeypatch):
    patch = run_node_with_smoke(monkeypatch, SmokeOutcome(ok=True, detail="no Dockerfile", skipped=True))
    assert patch["check_outcome"] == "passed"
    assert [step["name"] for step in patch["check_report"]["steps"]][-1] == "test"


def test_a_deploy_smoke_harness_crash_is_could_not_run_not_a_pass(monkeypatch):
    patch = run_node_with_smoke(monkeypatch, error=RuntimeError("docker socket gone"))
    assert patch["check_outcome"] == "could_not_run"
    assert "docker socket gone" in patch["error"]


def test_action_is_a_fail_closed_gate_at_version_1():
    assert (ACTION.name, ACTION.version, ACTION.node_type, ACTION.gate_policy) == ("check_dotnet", 1, "gate", "fail_closed")
