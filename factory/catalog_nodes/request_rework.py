"""Hands a failed check or a rejected review back to whoever can fix it, a limited number of times."""

from __future__ import annotations

from typing import Any

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl
from factory.file_sets import is_test_file
from factory.state import FactoryState, ReviewFinding

DEFAULT_MAX_REWORKS = 2
CODE = "code"
TESTS = "tests"

CATALOG_NODE = CatalogNode(
    name="request_rework",
    description=(
        "Turns a failed check or a rejected review into feedback and counts the attempt; "
        "rework_target says whether the coder (code) or the test writer (tests) should act, "
        "tests when every review finding asks for tests (fix_by). Past the limit it fails instead. "
        "Use when a loop should let the coder fix what a check or reviewer found. "
        "Do not use when a check could not run; the coder cannot fix that (ask_for_help does that)."
    ),
    input_schema={
        "type": "object",
        "properties": {"max_reworks": {"type": "integer", "default": DEFAULT_MAX_REWORKS, "minimum": 0}},
    },
    output_schema={
        "type": "object",
        "properties": {
            "rework_count": {"type": "integer"}, "feedback_reason": {"type": "string"},
            "rework_target": {"type": "string", "enum": [CODE, TESTS]},
        },
    },
    declared_writes=["rework_count", "feedback_reason", "rework_target", "error", "error_category"],
    timeout_seconds=10,
)

ACTION = describe_catalog_action(
    CATALOG_NODE, version=3, title="Request rework",
    reads=("error", "check_outcome", "check_report", "review_summary", "review_findings", "rework_count"),
    tags=("routing",), secrets=[],
)


def _check_feedback(report: dict[str, Any]) -> str:
    failed = next((step for step in report.get("steps") or [] if step.get("outcome") == "failed"), {})
    parts = [f"{report.get('check') or 'The check'} failed: {failed.get('summary') or report.get('reason') or ''}",
             f"Step: {failed['name']}" if failed.get("name") else "", failed.get("output_tail") or ""]
    return "\n".join(part for part in parts if part)


def _review_feedback(state: FactoryState) -> str:
    """Only the findings the target role may act on; the rest wait for a later round.

    The coder is locked out of test files, so a mixed review that listed both would have it attempt edits
    the platform reverts. The test findings are not dropped: the re-review after the coder's fix raises
    them again, and then every remaining finding is for the test writer.
    """
    target = _rework_target(state)
    findings = state.review_findings or []
    mine = [f for f in findings if _fix_by(f) == target]
    lines = [f"- {f.file}:{f.line} {f.description}" for f in mine]
    waiting = len(findings) - len(mine)
    noun = "finding" if waiting == 1 else "findings"
    note = [f"({waiting} {noun} for the test writer will be handled in a later round.)"] if waiting else []
    return "\n".join(["The reviewer asked for changes: " + (state.review_summary or ""), *lines, *note])


def _check_failed(state: FactoryState) -> bool:
    return state.check_outcome == "failed" and bool(state.check_report)


def _review_rejected(state: FactoryState) -> bool:
    return bool(state.review_summary) and not state.review_passed


def _fix_by(finding: ReviewFinding) -> str:
    """The reviewer's own answer. Before it had to give one, a finding in a test file was the best evidence of tests."""
    if finding.fix_by:
        return finding.fix_by
    return TESTS if finding.file and is_test_file(finding.file) else CODE


def _rework_target(state: FactoryState) -> str:
    """Tests only when every finding asks for tests: the coder may not edit tests and would give up on them.

    Not decided by file: a request for missing tests points at the untested code file.
    """
    if _check_failed(state) or not _review_rejected(state):
        return CODE
    wanted = [_fix_by(finding) for finding in state.review_findings or []]
    return TESTS if wanted and all(who == TESTS for who in wanted) else CODE


def _feedback(state: FactoryState) -> str:
    if _check_failed(state):
        return _check_feedback(state.check_report)
    if _review_rejected(state):
        return _review_feedback(state)
    return state.error or "The previous attempt was rejected without a reason."


class RequestRework(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        params = (state.lifecycle_context or {}).get("params") or {}
        limit = int(params.get("max_reworks", DEFAULT_MAX_REWORKS))
        feedback = _feedback(state)
        if state.rework_count >= limit:
            return state.model_copy(update={"error": f"rework limit reached after {state.rework_count} attempts: {feedback}"})
        return state.model_copy(update={
            "rework_count": state.rework_count + 1, "feedback_reason": feedback,
            "rework_target": _rework_target(state),
            "error": None, "error_category": None,
        })


NODE_IMPL = RequestRework()
