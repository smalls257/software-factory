import subprocess

import pytest

from factory.nodes import post_review_verdict as node
from factory.state import FactoryState

APPROVE = {"verdict": "approve", "summary": "Looks right.", "comments": [], "blocking_questions": []}


@pytest.fixture
def posted(monkeypatch):
    calls = []
    monkeypatch.setattr(node, "get_installation_token", lambda identity: identity)
    monkeypatch.setattr(node, "run_in_sandbox", lambda cmd, cwd, container_id=None: subprocess.CompletedProcess(cmd, 0, "abc123\n", ""))
    monkeypatch.setattr(node, "post_review", lambda repo, pr, output, headers, commit_sha, token: calls.append(
        (repo, pr, output.verdict, headers["Authorization"], commit_sha)))
    return calls


def run(report, **state):
    return node.post_review_verdict_node(
        FactoryState(**{"task": "t", "repo": "o/r", "pr_number": 5, "workspace": "/w", "agent_report": report, **state}))


def test_an_approval_is_posted_as_the_reviewer_and_passes(posted):
    patch = run(APPROVE)

    assert posted == [("o/r", 5, "approve", "Bearer reviewer", "abc123")]
    assert patch["review_passed"] is True and "error" not in patch


def test_requested_changes_do_not_pass_and_keep_their_line_comments(posted):
    comment = {"file": "main.py", "line": 7, "message": "validate the title"}
    patch = run({**APPROVE, "verdict": "request_changes", "comments": [comment]})

    assert patch["review_passed"] is False and "error" not in patch
    assert (patch["review_findings"][0].file, patch["review_findings"][0].line) == ("main.py", 7)


def test_a_reviewer_with_questions_stops_the_run(posted):
    patch = run({**APPROVE, "verdict": "needs_info", "blocking_questions": ["Which database?"]})

    assert patch["review_passed"] is False and "Which database?" in patch["error"]


@pytest.mark.parametrize("report", [None, {}, {"summary": "no verdict"}, {**APPROVE, "verdict": "lgtm"}])
def test_a_missing_or_unknown_verdict_never_passes(posted, report):
    patch = run(report)

    assert patch["review_passed"] is False and patch["error"] and posted == []


def test_no_pull_request_is_an_error(posted):
    assert "no open pull request" in run(APPROVE, pr_number=None)["error"]


def test_a_review_github_refuses_never_passes(posted, monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("422 can not approve your own pull request")
    monkeypatch.setattr(node, "post_review", refuse)

    patch = run(APPROVE)

    assert patch["review_passed"] is False and "422" in patch["error"]


def test_the_reviewed_commit_is_read_inside_the_runs_sandbox(posted, monkeypatch):
    seen = []

    def sandbox_git(cmd, cwd, container_id=None):
        seen.append(container_id)
        return subprocess.CompletedProcess(cmd, 0, "def456\n", "")

    monkeypatch.setattr(node, "run_in_sandbox", sandbox_git)
    run(APPROVE, container_id="codespace-1")

    assert seen == ["codespace-1"] and posted[0][4] == "def456"


def test_an_unreadable_commit_fails_the_post_instead_of_reviewing_an_empty_sha(posted, monkeypatch):
    monkeypatch.setattr(node, "run_in_sandbox", lambda cmd, cwd, container_id=None: subprocess.CompletedProcess(cmd, 128, "", "not a git repository"))
    patch = run(APPROVE)

    assert posted == [] and patch["review_passed"] is False and "not a git repository" in patch["error"]
