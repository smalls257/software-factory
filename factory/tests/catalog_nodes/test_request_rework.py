import asyncio

from factory.catalog_nodes.request_rework import NODE_IMPL
from factory.checks.contract import CheckOutcome, StepResult, conclude, to_state_patch
from factory.state import FactoryState, ReviewFinding


def run(max_reworks=2, **state):
    ctx = {"params": {"max_reworks": max_reworks}}
    return asyncio.run(NODE_IMPL.run(FactoryState(task="t", lifecycle_context=ctx, **state)))


def failed_check():
    step = StepResult(name="test", command=("pytest",), outcome=CheckOutcome.FAILED, exit_code=1,
                      summary="2 failed", output_tail="assert 1 == 2", counts={})
    return to_state_patch(conclude("check_python", [step], {}))


def test_a_failed_check_becomes_feedback_and_clears_the_failure():
    out = run(**failed_check())

    assert (out.rework_count, out.error, out.error_category) == (1, None, None)
    assert "2 failed" in out.feedback_reason and "assert 1 == 2" in out.feedback_reason


def test_a_rejected_review_becomes_feedback_even_after_a_passed_check():
    finding = ReviewFinding(description="validate the title", file="main.py", line=7)
    out = run(check_outcome="passed", review_summary="Missing validation.", review_findings=[finding])

    assert "Missing validation." in out.feedback_reason and "main.py:7 validate the title" in out.feedback_reason


def test_a_check_that_fails_after_a_rejected_review_reports_the_check():
    out = run(rework_count=1, review_summary="old review", **failed_check())

    assert "old review" not in out.feedback_reason


def test_past_the_limit_it_fails_and_keeps_the_count():
    out = run(rework_count=2, **failed_check())

    assert out.error.startswith("rework limit reached after 2 attempts") and out.rework_count == 2
    assert out.feedback_reason is None


def test_a_limit_of_zero_refuses_the_first_attempt():
    assert run(max_reworks=0, **failed_check()).error.startswith("rework limit reached")


def findings(*files, fix_by=None):
    return [ReviewFinding(description="cover it", file=file, line=3, fix_by=fix_by) for file in files]


def test_a_request_for_missing_tests_goes_to_the_test_writer_though_it_points_at_the_untested_code():
    # The reviewer of the 2026-12-17 run named src/todos.ts: the test file did not exist yet.
    out = run(check_outcome="passed", review_summary="The diff adds no tests.",
              review_findings=findings("src/todos.ts", fix_by="tests"))

    assert out.rework_target == "tests"


def test_findings_that_all_ask_for_tests_go_to_the_test_writer():
    out = run(check_outcome="passed", review_summary="Add tests.", review_findings=findings("a.ts", "b.ts", fix_by="tests"))

    assert out.rework_target == "tests"


def _mixed_review():
    code = ReviewFinding(description="off by one in the loop", file="src/todos.ts", line=4, fix_by="code")
    tests = ReviewFinding(description="assert the empty list", file="src/todos.test.ts", line=9, fix_by="tests")
    return run(check_outcome="passed", review_summary="Fix.", review_findings=[tests, code])


def test_a_mixed_review_goes_to_the_coder_first():
    assert _mixed_review().rework_target == "code"


def test_the_coder_is_not_told_to_do_the_test_work_it_is_locked_out_of():
    feedback = _mixed_review().feedback_reason

    assert "off by one in the loop" in feedback
    assert "assert the empty list" not in feedback and "todos.test.ts" not in feedback


def test_the_coder_is_told_the_test_findings_are_left_for_the_test_writer():
    assert "1 finding for the test writer" in _mixed_review().feedback_reason


def test_the_test_writer_gets_only_the_test_findings_when_the_review_comes_back_with_them():
    only_tests = ReviewFinding(description="assert the empty list", file="src/todos.test.ts", line=9, fix_by="tests")
    out = run(check_outcome="passed", review_summary="Fix.", review_findings=[only_tests])

    assert out.rework_target == "tests" and "assert the empty list" in out.feedback_reason


def test_a_finding_from_before_fix_by_existed_is_read_from_its_file():
    legacy_tests = findings("src/todos.test.ts", "tests/test_x.py")
    legacy_mixed = findings("src/todos.test.ts", "src/todos.ts")

    assert run(check_outcome="passed", review_summary="x", review_findings=legacy_tests).rework_target == "tests"
    assert run(check_outcome="passed", review_summary="x", review_findings=legacy_mixed).rework_target == "code"


def test_a_legacy_finding_without_a_file_goes_to_the_coder():
    assert run(check_outcome="passed", review_summary="x", review_findings=findings(None)).rework_target == "code"


def test_a_review_without_findings_goes_to_the_coder():
    assert run(check_outcome="passed", review_summary="No.", review_findings=[]).rework_target == "code"


def test_a_failed_check_goes_to_the_coder_whatever_an_earlier_review_said():
    out = run(rework_target="tests", review_summary="old", review_findings=findings("a.ts", fix_by="tests"), **failed_check())

    assert out.rework_target == "code"


def test_a_rejection_at_the_gate_goes_to_the_coder_even_if_the_approved_review_named_tests():
    out = run(review_passed=True, review_summary="ok", review_findings=findings("a.ts", fix_by="tests"), error="Gate rejected: no")

    assert out.rework_target == "code"
