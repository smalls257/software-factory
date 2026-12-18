"""check_go over a fake exec: every outcome, and that nothing runs when there is no go.mod."""

from __future__ import annotations

import json

from factory.checks import ExecResult, to_state_patch
from factory.nodes.check_go import ACTION, run_go_check

GO_TEST = ("go", "test", "-json", "./...")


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


def event(action, package="example.com/calc", test=None):
    return json.dumps({"Action": action, "Package": package, **({"Test": test} if test else {})})


def go_test_prints(*events, exit_code=0):
    return {GO_TEST: ExecResult(exit_code, "\n".join(events) + "\n", "")}


def test_no_go_mod_is_could_not_run_and_nothing_else_runs():
    sandbox = FakeSandbox(missing_files=("go.mod",))
    report = run_go_check(sandbox)
    assert (report.outcome.value, report.reason) == ("could_not_run", "no go.mod in the workspace")
    assert not any(command[0] == "go" for command in sandbox.commands)


def test_all_green_with_tests_passes_with_four_steps_and_the_go_version():
    sandbox = FakeSandbox(by_command={
        ("go", "version"): ExecResult(0, "go version go1.22.0 linux/amd64\n", ""),
        **go_test_prints(event("pass", test="TestAdd"), event("pass")),
    })
    report = run_go_check(sandbox)
    assert report.outcome.value == "passed"
    assert [step.name for step in report.steps] == ["download", "build", "vet", "test"]
    assert report.tool_versions["go"].startswith("go version go1.22.0")


def test_a_package_with_no_test_files_is_failed_no_tests():
    report = run_go_check(FakeSandbox(by_command=go_test_prints(event("skip"))))
    assert (report.outcome.value, report.reason) == ("failed", "no tests")


def test_a_parent_whose_subtests_all_skipped_does_not_count_as_a_test():
    events = [event("skip", test="TestAdd/a"), event("skip", test="TestAdd/b"), event("pass", test="TestAdd")]
    report = run_go_check(FakeSandbox(by_command=go_test_prints(*events)))
    assert (report.outcome.value, report.reason) == ("failed", "no tests")


def test_subtests_count_once_and_their_parent_does_not():
    events = [event("pass", test="TestAdd/a"), event("pass", test="TestAdd/b"), event("pass", test="TestAdd")]
    report = run_go_check(FakeSandbox(by_command=go_test_prints(*events)))
    assert report.steps[-1].counts == {"tests": 2}


def test_counts_are_summed_over_every_package_even_with_the_same_test_name():
    events = [event("pass", "example.com/a", "TestX"), event("pass", "example.com/b", "TestX")]
    report = run_go_check(FakeSandbox(by_command=go_test_prints(*events)))
    assert report.steps[-1].counts == {"tests": 2}


def test_a_failing_test_is_failed_and_the_error_names_the_check():
    events = [event("fail", test="TestAdd"), event("fail")]
    report = run_go_check(FakeSandbox(by_command=go_test_prints(*events, exit_code=1)))
    assert report.outcome.value == "failed"
    assert to_state_patch(report)["error"].startswith("check_go failed:")


def test_a_vet_failure_stops_before_the_tests_run():
    sandbox = FakeSandbox(by_command={("go", "vet", "./..."): ExecResult(1, "", "vet: bad printf")})
    report = run_go_check(sandbox)
    assert (report.outcome.value, report.steps[-1].name) == ("failed", "vet")
    assert GO_TEST not in sandbox.commands


def test_go_exit_127_is_could_not_run_in_the_infra_category():
    sandbox = FakeSandbox(by_command={("go", "mod", "download"): ExecResult(127, "", "")})
    patch = to_state_patch(run_go_check(sandbox))
    assert (patch["check_outcome"], patch["error_category"]) == ("could_not_run", "infra")


def test_no_patch_carries_the_infra_failure_flag():
    for sandbox in (FakeSandbox(missing_files=("go.mod",)), FakeSandbox(by_command=go_test_prints(event("skip")))):
        assert "gate_infra_failure" not in to_state_patch(run_go_check(sandbox))


def test_action_is_a_fail_closed_gate_at_version_1():
    assert (ACTION.name, ACTION.version, ACTION.node_type, ACTION.gate_policy) == ("check_go", 1, "gate", "fail_closed")
