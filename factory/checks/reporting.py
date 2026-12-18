"""Make a check's verdict visible outside the run: a log line and the pass/fail scores.

Violation prevented: Black Box. `to_state_patch` only writes state, so without this a
failed check leaves no trace in the worker log or on the trace dashboard.
"""
from __future__ import annotations

import logging

from factory.checks.contract import CheckOutcome, CheckReport
from factory.nodes._shared import emit_gate_scores

logger = logging.getLogger(__name__)


def publish_check_verdict(report: CheckReport) -> None:
    if report.outcome is CheckOutcome.PASSED:
        logger.info("check %s passed", report.check)
    else:
        logger.warning("check %s %s: %s", report.check, report.outcome.value, report.reason)
    # A check that never ran says nothing about the code; scoring it would lower the pass rate.
    if report.outcome is not CheckOutcome.COULD_NOT_RUN:
        emit_gate_scores(passed=report.outcome is CheckOutcome.PASSED)


def summarize_tests(report: CheckReport) -> str:
    """One line about the `test` step, or why the check ended before reaching it."""
    test_step = next((step for step in report.steps if step.name == "test"), None)
    if test_step is None:
        return report.reason
    if test_step.outcome is CheckOutcome.PASSED:
        return f"{test_step.counts['tests']} tests passed"
    return test_step.summary
