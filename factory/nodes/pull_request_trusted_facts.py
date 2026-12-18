"""The pull request as GitHub holds it: the facts a merge decision may trust.

Violation prevented: Infected Core in the merge decision. The sandbox is writable by the agent
whose pull request is being scored, so a policy file, a changed-file list or a diff read from
its checkout is the agent grading its own work (F-05). Every fact here comes from the GitHub
API with the worker's own token, and the policy comes from the base branch, which the agent's
branch cannot rewrite. A failed read raises, so the node routes to a human instead of
quietly scoring against defaults (Silent Fallback).
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from factory.merge_policy import POLICY_FILE

_API = "https://api.github.com"
_PAGE_SIZE = 100
_FILE_LIST_CAP = 3000  # GitHub stops listing a pull request's files here; a longer list would be a silent truncation
_JSON = "application/vnd.github+json"


class PullRequestFactsUnavailable(RuntimeError):
    """GitHub would not say what the pull request changes, so it cannot be scored."""


@dataclass(frozen=True)
class ChangedFiles:
    paths: list[str]
    lines_changed: int


class GitHubPullRequestFacts:
    def __init__(self, repo: str, pr_number: int, token: str, *, timeout: int = 20):
        self._repo = repo
        self._pr_number = pr_number
        self._headers = {"Authorization": f"Bearer {token}"}
        self._timeout = timeout

    def base_policy_text(self) -> str | None:
        """The policy file on the base branch, or None when the repo has none."""
        response = self._get(
            f"/repos/{self._repo}/contents/{POLICY_FILE}",
            accept="application/vnd.github.raw+json", params={"ref": self._base_ref()}, missing_ok=True,
        )
        return None if response.status_code == 404 else response.text

    def head_sha(self) -> str:
        """The commit the pull request points at right now; the merge is pinned to it."""
        return self._get(f"/repos/{self._repo}/pulls/{self._pr_number}", accept=_JSON).json()["head"]["sha"]

    def changed_files(self) -> ChangedFiles:
        files = self._all_files()
        paths = [path for f in files for path in (f["filename"], f.get("previous_filename")) if path]
        return ChangedFiles(paths, sum(f.get("additions", 0) + f.get("deletions", 0) for f in files))

    def full_diff(self, max_chars: int) -> str:
        diff = self._get(f"/repos/{self._repo}/pulls/{self._pr_number}", accept="application/vnd.github.diff").text
        return diff[:max_chars] + "\n... (diff truncated)" if len(diff) > max_chars else diff

    def _base_ref(self) -> str:
        return self._get(f"/repos/{self._repo}/pulls/{self._pr_number}", accept=_JSON).json()["base"]["ref"]

    def _all_files(self) -> list[dict]:
        files: list[dict] = []
        for page in range(1, _FILE_LIST_CAP // _PAGE_SIZE + 1):
            batch = self._get(
                f"/repos/{self._repo}/pulls/{self._pr_number}/files",
                accept=_JSON, params={"per_page": _PAGE_SIZE, "page": page},
            ).json()
            files += batch
            if len(batch) < _PAGE_SIZE:
                return files
        raise PullRequestFactsUnavailable(f"the pull request changes {_FILE_LIST_CAP}+ files; GitHub will not list them all")

    def _get(self, path: str, *, accept: str, params: dict | None = None, missing_ok: bool = False) -> httpx.Response:
        try:
            response = httpx.get(f"{_API}{path}", headers={**self._headers, "Accept": accept}, params=params, timeout=self._timeout)
        except httpx.HTTPError as exc:
            raise PullRequestFactsUnavailable(f"GitHub request {path} failed: {exc}") from exc
        if response.status_code == 404 and missing_ok:
            return response
        if not response.is_success:
            raise PullRequestFactsUnavailable(f"GitHub answered {response.status_code} for {path}: {response.text[:200]}")
        return response
