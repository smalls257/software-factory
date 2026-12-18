"""A reviewer must say who fixes each finding; the platform refuses a submission that does not."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from factory.generic_agent_setup import schema_from_output_contract
from factory.nodes.post_review_verdict import _recorded
from factory.schemas.reviewer_output import ReviewComment, ReviewerOutput

KIT_AGENT = Path(__file__).resolve().parents[2] / "starter-kit" / "agents" / "pull_request_reviewer.json"


def reviewer_contract():
    return json.loads(KIT_AGENT.read_text())["output_contract"]


def report(comment: dict) -> dict:
    return {"verdict": "request_changes", "summary": "s", "comments": [comment], "blocking_questions": []}


def test_a_submission_whose_comment_lacks_fix_by_is_rejected():
    schema = schema_from_output_contract(reviewer_contract())

    with pytest.raises(ValidationError, match="fix_by"):
        schema.model_validate(report({"file": "src/todos.ts", "line": 3, "message": "no tests"}))


def test_a_submission_naming_who_fixes_each_comment_is_accepted():
    schema = schema_from_output_contract(reviewer_contract())

    schema.model_validate(report({"file": "src/todos.ts", "line": 3, "message": "no tests", "fix_by": "tests"}))


def test_fix_by_outside_code_and_tests_is_rejected():
    with pytest.raises(ValidationError):
        ReviewComment(file="a.ts", line=1, message="m", fix_by="somebody")


def test_the_recorded_finding_keeps_who_must_act():
    output = ReviewerOutput(verdict="request_changes", summary="s",
                            comments=[ReviewComment(file="src/todos.ts", line=3, message="m", fix_by="tests")])

    assert _recorded(output)["review_findings"][0].fix_by == "tests"


def test_a_comment_from_a_run_pinned_before_fix_by_still_parses_without_one():
    assert ReviewComment(file="a.ts", line=1, message="m").fix_by is None
