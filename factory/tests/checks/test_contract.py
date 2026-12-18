import pytest

from factory.checks import CheckOutcome, StepResult, conclude, could_not_run, to_state_patch
from factory.pipeline.step_policy import _apply_patch
from factory.state import FactoryState


def step(outcome: CheckOutcome, summary: str = "s") -> StepResult:
    return StepResult("build", outcome, ("tool",), 0, {}, summary, "")


def test_zero_steps_is_could_not_run_never_passed():
    report = conclude("check_x", [], {})
    assert report.outcome is CheckOutcome.COULD_NOT_RUN
    assert report.reason == "no checks ran"


def test_all_passed_steps_pass():
    assert conclude("check_x", [step(CheckOutcome.PASSED)], {}).outcome is CheckOutcome.PASSED


def test_failed_step_fails_the_report():
    report = conclude("check_x", [step(CheckOutcome.PASSED), step(CheckOutcome.FAILED, "bad")], {})
    assert (report.outcome, report.reason) == (CheckOutcome.FAILED, "bad")


def test_could_not_run_step_outranks_failed_step():
    steps = [step(CheckOutcome.FAILED), step(CheckOutcome.COULD_NOT_RUN, "no tool")]
    assert conclude("check_x", steps, {}).outcome is CheckOutcome.COULD_NOT_RUN


def test_passed_patch():
    patch = to_state_patch(conclude("check_x", [step(CheckOutcome.PASSED)], {"py": "3.12"}))
    assert patch["check_outcome"] == "passed" and patch["gate_passed"] is True
    assert patch["error"] is None and "error_category" not in patch
    assert patch["check_report"]["tool_versions"] == {"py": "3.12"}


def test_failed_patch():
    patch = to_state_patch(conclude("check_x", [step(CheckOutcome.FAILED, "2 tests failed")], {}))
    assert patch["check_outcome"] == "failed" and patch["gate_passed"] is False
    assert patch["error"] == "check_x failed: 2 tests failed"
    assert "error_category" not in patch


def test_could_not_run_patch():
    patch = to_state_patch(could_not_run("check_x", "no pyproject"))
    assert patch["check_outcome"] == "could_not_run" and patch["gate_passed"] is False
    assert patch["error"] == "COULD_NOT_RUN check_x: no pyproject"
    assert patch["error_category"] == "infra"


@pytest.mark.parametrize("outcome", list(CheckOutcome))
def test_patch_never_sets_gate_infra_failure(outcome):
    patch = to_state_patch(conclude("check_x", [step(outcome)], {}))
    assert "gate_infra_failure" not in patch


def test_check_report_shape():
    report = to_state_patch(conclude("check_x", [step(CheckOutcome.PASSED)], {}))["check_report"]
    assert set(report) == {"check", "outcome", "reason", "tool_versions", "steps"}
    assert set(report["steps"][0]) == {
        "name", "outcome", "command", "exit_code", "counts", "summary", "output_tail"}
    assert report["steps"][0]["command"] == ["tool"]
    assert report["steps"][0]["outcome"] == "passed"


@pytest.mark.parametrize("outcome", list(CheckOutcome))
def test_patch_survives_apply_patch(outcome):
    patch = to_state_patch(conclude("check_x", [step(outcome, "why")], {}))
    state = _apply_patch(FactoryState(), patch)
    for key in ("check_outcome", "check_report", "gate_passed", "error"):
        assert state[key] == patch[key]
