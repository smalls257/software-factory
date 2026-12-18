"""The factory never merges past a required human review, and says so instead of failing.

Violation prevented: Silent Fallback. A merge that GitHub only allowed because the token's user can
bypass branch protection would count the factory's own review as the human approval it never got.
"""
import httpx
import pytest

from factory.nodes import merge_pull_request as node

AWAITING = "awaiting required human review"


class FakeGitHub:
    def __init__(self, decision, merge_status=200, merge_text="{}"):
        # A list is one answer per question, so a review can arrive between two questions.
        self.decisions = list(decision) if isinstance(decision, list) else [decision]
        self.merge_status, self.merge_text = merge_status, merge_text
        self.calls = []

    def respond(self, method, url, **kw):
        self.calls.append((method, url.rsplit("/", 1)[-1], kw.get("json")))
        if url.endswith("/graphql"):
            decision = self.decisions.pop(0) if len(self.decisions) > 1 else self.decisions[0]
            body = {"data": {"repository": {"pullRequest": {"reviewDecision": decision}}}}
            return httpx.Response(200, json=body)
        if url.endswith("/merge"):
            return httpx.Response(self.merge_status, text=self.merge_text)
        return httpx.Response(200, json={"merged": False, "draft": False, "title": "Add slugify"})

    def merged(self):
        return any(m == "put" for m, _, _ in self.calls)

    def comments(self):
        return [j["body"] for m, n, j in self.calls if n == "comments"]


@pytest.fixture
def install(monkeypatch):
    def _install(github):
        monkeypatch.setattr(node, "get_installation_token", lambda: "token")
        monkeypatch.setattr(node, "signature", lambda identity, token: "SIGNED")
        for method in ("get", "put", "post"):
            monkeypatch.setattr(node.httpx, method, lambda url, _m=method, **kw: github.respond(_m, url, **kw))
        return github
    return _install


def _merge(**state):
    return node._merge_impl({"repo": "org/repo", "pr_number": 7, "pr_classification": "x", "pr_scored_head_sha": "abc123", **state})


def test_a_required_review_that_is_missing_leaves_the_pull_request_open(install):
    github = install(FakeGitHub("REVIEW_REQUIRED"))

    patch = _merge()

    assert patch == {"pr_merged": False, "pr_outcome": AWAITING}
    assert not github.merged()


def test_the_wait_is_explained_on_the_pull_request(install):
    github = install(FakeGitHub("REVIEW_REQUIRED"))

    _merge()

    [comment] = github.comments()
    assert "Awaiting required human review" in comment and "SIGNED" in comment
    assert "left the pull request open" in comment


def test_a_person_approving_at_the_gate_is_not_a_github_review(install):
    github = install(FakeGitHub("REVIEW_REQUIRED"))

    patch = _merge(approved_by_person=True)

    assert patch["pr_outcome"] == AWAITING and not github.merged()


@pytest.mark.parametrize("decision", [None, "APPROVED"])
def test_a_repository_that_needs_no_review_merges_as_before(install, decision):
    github = install(FakeGitHub(decision))

    patch = _merge()

    assert patch == {"pr_merged": True, "pr_merge_method": "auto"}
    assert github.merged()


def test_a_merge_github_refuses_for_a_missing_review_is_the_same_wait(install):
    install(FakeGitHub([None, "REVIEW_REQUIRED"], merge_status=405, merge_text="At least 1 approving review is required"))

    assert _merge() == {"pr_merged": False, "pr_outcome": AWAITING}


def test_a_refusal_for_another_reason_is_still_an_error(install):
    install(FakeGitHub("APPROVED", merge_status=405, merge_text="merge conflict"))

    patch = _merge()

    assert patch["pr_merged"] is False and "merge conflict" in patch["error"]


def test_a_review_status_github_will_not_give_is_an_error_not_a_merge(install):
    github = install(FakeGitHub("REVIEW_REQUIRED"))
    github.respond = lambda m, url, **kw: httpx.Response(200, json={"merged": False, "draft": False, "data": None, "errors": [{"message": "boom"}]})

    patch = _merge()

    assert "error" in patch and "boom" in patch["error"]
