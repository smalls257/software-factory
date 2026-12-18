from factory.checks import (
    CheckOutcome, CheckStep, ExecResult, conclude, file_exists, run_steps, tool_version,
)


class FakeExec:
    def __init__(self, *results: ExecResult):
        self.results = list(results)
        self.calls: list[tuple[tuple[str, ...], int]] = []

    def __call__(self, command, timeout):
        self.calls.append((command, timeout))
        return self.results.pop(0)


def ok(stdout="", stderr=""):
    return ExecResult(0, stdout, stderr)


def one(exec_result, **kwargs):
    fake = FakeExec(exec_result)
    return run_steps([CheckStep("t", ("tool", "x"), **kwargs)], fake)[0]


def test_exec_receives_exact_command_and_timeout():
    fake = FakeExec(ok())
    run_steps([CheckStep("build", ("dotnet", "build", "-c", "Release"), timeout_seconds=42)], fake)
    assert fake.calls == [(("dotnet", "build", "-c", "Release"), 42)]


def test_exit_zero_passes():
    assert one(ok()).outcome is CheckOutcome.PASSED


def test_exit_one_fails():
    assert one(ExecResult(1, "", "boom")).outcome is CheckOutcome.FAILED


def test_tool_missing_exit_codes_could_not_run():
    for code in (126, 127):
        assert one(ExecResult(code, "", "")).outcome is CheckOutcome.COULD_NOT_RUN


def test_timeout_could_not_run():
    assert one(ExecResult(124, "", "")).outcome is CheckOutcome.COULD_NOT_RUN
    assert one(ExecResult(1, "", "", timed_out=True)).outcome is CheckOutcome.COULD_NOT_RUN


def test_required_count_zero_fails_with_no_key():
    result = one(ok("0 tests"), parse_counts=lambda text: {"tests": 0}, require_counts=("tests",))
    assert (result.outcome, result.summary) == (CheckOutcome.FAILED, "no tests")


def test_required_count_absent_fails():
    result = one(ok(), parse_counts=lambda text: {}, require_counts=("tests",))
    assert result.outcome is CheckOutcome.FAILED


def test_required_count_present_passes_and_records_counts():
    result = one(ok("5 passed"), parse_counts=lambda text: {"tests": 5}, require_counts=("tests",))
    assert (result.outcome, result.counts) == (CheckOutcome.PASSED, {"tests": 5})


def test_stops_at_first_step_that_did_not_pass():
    fake = FakeExec(ok(), ExecResult(1, "", ""), ok())
    steps = [CheckStep(n, (n,)) for n in ("a", "b", "c")]
    results = run_steps(steps, fake)
    assert [r.name for r in results] == ["a", "b"] and len(fake.calls) == 2


def test_output_tail_is_last_4000_chars_of_stdout_and_stderr():
    result = one(ok("x" * 5000, "END"))
    assert len(result.output_tail) == 4000 and result.output_tail.endswith("END")


def test_empty_step_list_cannot_conclude_as_pass():
    assert conclude("c", run_steps([], FakeExec()), {}).outcome is CheckOutcome.COULD_NOT_RUN


def test_file_exists_probes_through_exec():
    fake = FakeExec(ok(), ExecResult(1, "", ""))
    assert file_exists(fake, "pyproject.toml") is True
    assert file_exists(fake, "missing") is False
    assert fake.calls[0][0] == ("test", "-e", "pyproject.toml")


def test_tool_version_first_line_or_none():
    assert tool_version(FakeExec(ok("Python 3.12.1\nmore")), ("python", "--version")) == "Python 3.12.1"
    assert tool_version(FakeExec(ExecResult(127, "", "")), ("nope",)) is None
    assert tool_version(FakeExec(ok("")), ("quiet",)) is None
