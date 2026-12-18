"""A review posted with a personal access token cannot approve its own pull request, so it says so instead."""
from __future__ import annotations

import httpx
import pytest

from factory.nodes import review_submission as submission
from factory.schemas.reviewer_output import ReviewComment, ReviewerOutput


@pytest.fixture
def posted(monkeypatch):
    sent = []
    changed_file = {"filename": "a.py", "patch": "@@ -0,0 +1,2 @@\n+x\n+y"}
    monkeypatch.setattr(submission.httpx, "get", lambda url, **kw: httpx.Response(200, json=[changed_file]))
    monkeypatch.setattr(
        submission.httpx, "post",
        lambda url, **kw: sent.append((url, kw["json"])) or httpx.Response(200, json={}),
    )
    return sent


def _in_mode(monkeypatch, mode: str):
    monkeypatch.setattr(submission, "active_auth_mode", lambda: mode)
    monkeypatch.setattr(submission, "signature", lambda identity, token: f"SIGNED-AS-{mode.upper()}")


def _review(verdict: str) -> ReviewerOutput:
    comment = ReviewComment(file="a.py", line=1, message="rename this")
    return ReviewerOutput(verdict=verdict, summary="Looks fine.", comments=[comment])


def _post(verdict: str) -> dict:
    submission.post_review("org/repo", 7, _review(verdict), {}, "abc123", token="tok")


@pytest.mark.parametrize("verdict, event", [
    ("approve", "APPROVE"), ("request_changes", "REQUEST_CHANGES"), ("needs_info", "COMMENT"),
])
def test_an_app_review_keeps_the_verdict_as_the_github_event(monkeypatch, posted, verdict, event):
    _in_mode(monkeypatch, "app")

    _post(verdict)

    assert posted[0][1]["event"] == event


@pytest.mark.parametrize("verdict", ["approve", "request_changes", "needs_info"])
def test_a_pat_review_is_always_a_comment(monkeypatch, posted, verdict):
    _in_mode(monkeypatch, "pat")

    _post(verdict)

    assert posted[0][1]["event"] == "COMMENT"


def test_a_pat_review_states_the_verdict_and_why_it_is_only_a_comment(monkeypatch, posted):
    _in_mode(monkeypatch, "pat")

    _post("request_changes")

    body = posted[0][1]["body"]
    assert "Verdict: Request Changes" in body
    assert "author" in body and "SIGNED-AS-PAT" in body
    assert "github.com/apps" not in body


def test_an_app_review_does_not_apologize_for_being_a_comment(monkeypatch, posted):
    _in_mode(monkeypatch, "app")

    _post("approve")

    assert "SIGNED-AS-APP" in posted[0][1]["body"]
    assert "author" not in posted[0][1]["body"]


def test_inline_comments_carry_the_signature_of_the_identity_that_posted(monkeypatch, posted):
    _in_mode(monkeypatch, "pat")

    _post("approve")

    assert "SIGNED-AS-PAT" in posted[0][1]["comments"][0]["body"]


def test_a_review_footer_names_the_reviewer_bot_not_the_primary_agent(monkeypatch, posted):
    monkeypatch.setattr(submission, "active_auth_mode", lambda: "app")

    _post("approve")

    body = posted[0][1]["body"]
    assert "software-factory-reviewer" in body
    assert "software-factory-agents" not in body
