"""GitHubPullRequestFacts asks GitHub, with the right ref, and refuses to guess when GitHub will not answer."""

from __future__ import annotations

import httpx
import pytest

from factory.nodes.pull_request_trusted_facts import GitHubPullRequestFacts, PullRequestFactsUnavailable


class FakeGitHub:
    """Answers the routes the source uses and records what it was asked."""

    def __init__(self, *, base="release", policy: str | None = "auto_merge:\n  enabled: true\n", files=None, status=200):
        self.base, self.policy, self.files, self.status = base, policy, files or [], status
        self.requests: list[tuple[str, dict]] = []

    def __call__(self, url, headers, params=None, timeout=None):
        path = url.removeprefix("https://api.github.com")
        self.requests.append((path, dict(params or {})))
        if self.status != 200:
            return httpx.Response(self.status, text="boom", request=httpx.Request("GET", url))
        return httpx.Response(**{"status_code": 200, **self._body(path, params or {})}, request=httpx.Request("GET", url))

    def _body(self, path, params):
        if path.endswith("/contents/.factory/merge-policy.yaml"):
            return {"text": self.policy} if self.policy is not None else {"status_code": 404, "text": "{}"}
        if path.endswith("/files"):
            page = params["page"]
            return {"json": self.files[(page - 1) * 100: page * 100]}
        return {"json": {"base": {"ref": self.base}}}


def _source(monkeypatch, fake):
    monkeypatch.setattr(httpx, "get", fake)
    return GitHubPullRequestFacts("acme/api", 7, "tkn")


def test_the_policy_is_read_at_the_base_ref_not_the_head(monkeypatch):
    fake = FakeGitHub(base="release")

    assert "enabled: true" in _source(monkeypatch, fake).base_policy_text()

    assert ("/repos/acme/api/contents/.factory/merge-policy.yaml", {"ref": "release"}) in fake.requests


def test_a_base_branch_without_a_policy_file_is_none_not_an_error(monkeypatch):
    assert _source(monkeypatch, FakeGitHub(policy=None)).base_policy_text() is None


def test_changed_files_and_lines_come_from_the_files_listing_including_rename_origins(monkeypatch):
    files = [
        {"filename": "b.py", "previous_filename": "a.py", "additions": 3, "deletions": 1},
        {"filename": "c.py", "additions": 10, "deletions": 0},
    ]
    changed = _source(monkeypatch, FakeGitHub(files=files)).changed_files()

    assert changed.paths == ["b.py", "a.py", "c.py"] and changed.lines_changed == 14


def test_a_listing_longer_than_github_will_show_is_refused_not_truncated(monkeypatch):
    files = [{"filename": f"f{i}.py"} for i in range(3000)]

    with pytest.raises(PullRequestFactsUnavailable):
        _source(monkeypatch, FakeGitHub(files=files)).changed_files()


def test_a_github_error_raises_instead_of_yielding_an_empty_answer(monkeypatch):
    with pytest.raises(PullRequestFactsUnavailable, match="500"):
        _source(monkeypatch, FakeGitHub(status=500)).base_policy_text()
