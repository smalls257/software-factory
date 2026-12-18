"""Unified GitHub API client. All nodes use this instead of raw httpx calls."""

from __future__ import annotations

import httpx

_GITHUB_API = "https://api.github.com"
_GRAPHQL_API = "https://api.github.com/graphql"
_ACCEPT = "application/vnd.github+json"


class GitHubClient:
    def __init__(self, token: str, *, timeout: int = 15):
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": _ACCEPT,
        }
        self._timeout = timeout

    def post_issue_comment(self, repo: str, issue_number: int, body: str) -> dict:
        resp = httpx.post(
            f"{_GITHUB_API}/repos/{repo}/issues/{issue_number}/comments",
            headers=self._headers,
            json={"body": body},
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def create_pr(
        self, repo: str, *, title: str, head: str, base: str, body: str, draft: bool = False,
    ) -> dict:
        resp = httpx.post(
            f"{_GITHUB_API}/repos/{repo}/pulls",
            headers=self._headers,
            json={"title": title, "head": head, "base": base, "body": body, "draft": draft},
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def update_pr(self, repo: str, pr_number: int, **fields) -> dict:
        resp = httpx.patch(
            f"{_GITHUB_API}/repos/{repo}/pulls/{pr_number}",
            headers=self._headers,
            json=fields,
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def list_prs(self, repo: str, *, head: str, state: str = "all") -> list[dict]:
        resp = httpx.get(
            f"{_GITHUB_API}/repos/{repo}/pulls",
            headers=self._headers,
            params={"head": head, "state": state},
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def post_pr_review_comment(
        self, repo: str, pr_number: int, *, body: str, commit_id: str,
        path: str, line: int, side: str = "RIGHT",
    ) -> dict:
        # Individual inline comment on a PR diff line — distinct from the Reviews API
        # which GitHub blocks apps from using on their own PRs.
        resp = httpx.post(
            f"{_GITHUB_API}/repos/{repo}/pulls/{pr_number}/comments",
            headers=self._headers,
            json={"body": body, "commit_id": commit_id, "path": path, "line": line, "side": side},
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def get_pr(self, repo: str, pr_number: int) -> dict:
        resp = httpx.get(
            f"{_GITHUB_API}/repos/{repo}/pulls/{pr_number}",
            headers=self._headers,
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def get_pr_files(self, repo: str, pr_number: int) -> list[dict]:
        resp = httpx.get(
            f"{_GITHUB_API}/repos/{repo}/pulls/{pr_number}/files",
            headers=self._headers,
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def submit_pr_review(
        self, repo: str, pr_number: int, *, event: str, body: str, comments: list[dict],
    ) -> dict:
        resp = httpx.post(
            f"{_GITHUB_API}/repos/{repo}/pulls/{pr_number}/reviews",
            headers=self._headers,
            json={"event": event, "body": body, "comments": comments},
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def merge_pr(self, repo: str, pr_number: int, *, merge_method: str = "squash") -> dict:
        resp = httpx.put(
            f"{_GITHUB_API}/repos/{repo}/pulls/{pr_number}/merge",
            headers=self._headers,
            json={"merge_method": merge_method},
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def add_labels(self, repo: str, issue_number: int, labels: list[str]) -> None:
        resp = httpx.post(
            f"{_GITHUB_API}/repos/{repo}/issues/{issue_number}/labels",
            headers=self._headers,
            json={"labels": labels},
            timeout=self._timeout,
        )
        resp.raise_for_status()

    def remove_label(self, repo: str, issue_number: int, label: str) -> None:
        resp = httpx.delete(
            f"{_GITHUB_API}/repos/{repo}/issues/{issue_number}/labels/{label}",
            headers=self._headers,
            timeout=self._timeout,
        )
        # GitHub answers 404 when the label is not on the pull request, which is what was asked for.
        if resp.status_code != 404:
            resp.raise_for_status()

    def mark_ready_for_review(self, pull_request_node_id: str) -> dict:
        query = """
        mutation($id: ID!) {
            markPullRequestReadyForReview(input: {pullRequestId: $id}) {
                pullRequest { id }
            }
        }
        """
        resp = httpx.post(
            _GRAPHQL_API,
            headers=self._headers,
            json={"query": query, "variables": {"id": pull_request_node_id}},
            timeout=self._timeout,
        )
        resp.raise_for_status()
        # GraphQL returns HTTP 200 even on failure — errors appear in resp.json()["errors"].
        # Callers should check for that key if they need to distinguish success from failure.
        return resp.json()
