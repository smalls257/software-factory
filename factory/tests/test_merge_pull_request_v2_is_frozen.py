"""A published action version must not change under the loops pinned to it.

merge_pull_request@2 is wired into loops that have no edge for "awaiting required human review",
so its node keeps the behavior it was published with. The new behavior exists only at @3.
"""
import httpx

from factory.nodes import merge_pull_request as published
from factory.nodes import merge_pull_request_v2 as v2


def test_the_pinned_version_two_ref_still_resolves_to_the_frozen_node():
    assert published.merge_pull_request_node is v2.merge_pull_request_node
    assert published.ACTION.version == 3 and published.ACTION.entry != "merge_pull_request_node"


def test_version_two_still_merges_when_a_review_is_required_and_never_asks_graphql(monkeypatch):
    calls = []

    def respond(method, url, **kw):
        calls.append((method, url.rsplit("/", 1)[-1]))
        if url.endswith("/graphql"):
            return httpx.Response(200, json={"data": {"repository": {"pullRequest": {"reviewDecision": "REVIEW_REQUIRED"}}}})
        return httpx.Response(200, json={"merged": False, "draft": False})

    monkeypatch.setattr(v2, "get_installation_token", lambda: "token")
    for method in ("get", "put", "post"):
        monkeypatch.setattr(v2.httpx, method, lambda url, _m=method, **kw: respond(_m, url, **kw))

    patch = v2._merge_impl({"repo": "org/repo", "pr_number": 7})

    assert patch == {"pr_merged": True, "pr_merge_method": "auto"}
    assert ("post", "graphql") not in calls and ("put", "merge") in calls
    assert "pr_outcome" not in patch


def test_version_two_still_signs_with_the_app_link(monkeypatch):
    bodies = []
    monkeypatch.setattr(v2, "get_installation_token", lambda: "token")
    monkeypatch.setattr(v2.httpx, "get", lambda url, **kw: httpx.Response(200, json={"merged": False, "draft": False}))
    monkeypatch.setattr(v2.httpx, "put", lambda url, **kw: httpx.Response(200, json={}))
    monkeypatch.setattr(v2.httpx, "post", lambda url, **kw: bodies.append(kw["json"]) or httpx.Response(200, json={}))

    v2._merge_impl({"repo": "org/repo", "pr_number": 7})

    assert any("github.com/apps/software-factory-agents" in str(b) for b in bodies)
