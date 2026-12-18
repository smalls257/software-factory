"""The merge record on GitHub must say who decided: a person at the gate, or the risk score alone."""
import httpx
import pytest

from factory.cycle_checkpoint import gate_decision_patch
from factory.nodes import merge_pull_request as node


@pytest.fixture
def github(monkeypatch):
    sent = []

    def respond(method, url, **kwargs):
        sent.append((url.rsplit("/", 1)[-1], kwargs.get("json")))
        if url.endswith("/graphql"):
            return httpx.Response(200, json={"data": {"repository": {"pullRequest": {"reviewDecision": None}}}})
        return httpx.Response(200, json={"merged": False, "draft": False, "title": "Add slugify"})

    monkeypatch.setattr(node, "get_installation_token", lambda: "token")
    monkeypatch.setattr(node, "signature", lambda identity, token: "SIGNED")
    for method in ("get", "put", "post"):
        monkeypatch.setattr(node.httpx, method, lambda url, _m=method, **kw: respond(_m, url, **kw))
    return sent


def _merge(**state):
    return node._merge_impl({"repo": "org/repo", "pr_number": 7, "pr_classification": "x", "pr_scored_head_sha": "abc123", **state})


def test_a_merge_a_person_approved_is_not_called_automatic(github):
    patch = _merge(**gate_decision_patch({"approved": True}))

    assert patch == {"pr_merged": True, "pr_merge_method": "human"}
    assert "labels" not in [name for name, _ in github]
    sent = dict(github)
    assert "after a person approved it" in sent["comments"]["body"]
    assert "after a person approved it" in sent["merge"]["commit_message"]


def test_a_merge_nobody_approved_is_called_automatic(github):
    patch = _merge(gate_passed=True)  # passing checks set this too

    assert patch == {"pr_merged": True, "pr_merge_method": "auto"}
    sent = dict(github)
    assert sent["labels"] == {"labels": ["auto-merged"]}
    assert "Auto-merged" in sent["comments"]["body"]


def test_the_squash_commit_is_titled_after_the_pull_request_not_the_factory_step(github):
    _merge(gate_passed=True)

    assert dict(github)["merge"]["commit_title"] == "Add slugify (#7)"


def test_the_merge_is_pinned_to_the_head_the_risk_scorer_saw(github):
    # A commit pushed after scoring must make GitHub refuse the merge rather than ride in unreviewed.
    _merge(gate_passed=True, pr_scored_head_sha="abc123")

    assert dict(github)["merge"]["sha"] == "abc123"


def test_a_run_that_never_scored_the_pull_request_refuses_to_merge(github):
    # An unpinned merge would let a push between scoring and merging ride in unreviewed.
    patch = _merge(gate_passed=True, pr_scored_head_sha=None)

    assert patch["pr_merged"] is False and "no scored head commit" in patch["error"]
    assert "merge" not in dict(github)
