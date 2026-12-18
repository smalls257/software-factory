"""Submits a reviewer agent's verdict to GitHub as a formal pull request review.

Violation prevented: Leaky Narrative. post_review_verdict speaks in verdicts and findings; the
diff-line arithmetic, auth-mode event mapping and review payload shape stay behind post_review.
"""

from __future__ import annotations

import re

import httpx

from factory.github_app import active_auth_mode
from factory.github_identity import signature
from factory.schemas.reviewer_output import ReviewerOutput

_REVIEW_EVENTS = {"approve": "APPROVE", "request_changes": "REQUEST_CHANGES", "needs_info": "COMMENT"}

# GitHub rejects an APPROVE or REQUEST_CHANGES review from the author of the pull request, and in
# PAT mode the token's user pushed the branch. The verdict still drives the loop; only the event differs.
_COMMENT_ONLY_NOTE = (
    "_Posted as a comment: GitHub does not let the author of a pull request approve it or request "
    "changes on it, and this review runs with the author's personal access token._"
)


def post_review(
    repo: str,
    pr_number: int,
    output: ReviewerOutput,
    headers: dict,
    commit_sha: str,
    *,
    token: str,
) -> None:
    """Submit a formal GitHub PR review with inline comments and a verdict."""
    diffable = _diff_lines(repo, pr_number, headers)
    inline = [c for c in output.comments if c.line in diffable.get(c.file, set())]
    fallback = [c for c in output.comments if c not in inline]
    mode, sign = active_auth_mode(), signature("reviewer", token)
    payload = {
        "commit_id": commit_sha,
        "body": _review_body(output, fallback, mode, sign),
        "event": _review_event(output.verdict, mode),
        "comments": [
            {"path": c.file, "line": c.line, "side": "RIGHT", "body": _comment_body(c.message, sign)}
            for c in inline
        ],
    }
    _submit_review(repo, pr_number, headers, payload)


def _diff_lines(repo: str, pr_number: int, headers: dict) -> dict[str, set[int]]:
    """Return {file_path: set of line numbers} that are in the PR diff."""
    resp = httpx.get(
        f"https://api.github.com/repos/{repo}/pulls/{pr_number}/files",
        headers=headers,
        params={"per_page": 100},
    )
    if resp.status_code != 200:
        return {}
    return {f["filename"]: _added_line_numbers(f.get("patch", "")) for f in resp.json()}


def _added_line_numbers(patch: str) -> set[int]:
    lines: set[int] = set()
    current_line = 0
    for patch_line in patch.splitlines():
        if patch_line.startswith("@@"):
            current_line = _hunk_start(patch_line, current_line)
        elif not patch_line.startswith("-"):
            current_line += 1
            if patch_line.startswith("+"):
                lines.add(current_line)
    return lines


def _hunk_start(hunk_header: str, previous: int) -> int:
    match = re.search(r"\+(\d+)", hunk_header)
    return int(match.group(1)) - 1 if match else previous


def _comment_body(message: str, sign: str) -> str:
    return "\n".join([message, "", sign])


def _review_event(verdict: str, mode: str) -> str:
    return "COMMENT" if mode == "pat" else _REVIEW_EVENTS.get(verdict, "COMMENT")


def _review_body(output: ReviewerOutput, fallback: list, mode: str, sign: str) -> str:
    icon = "✅" if output.verdict == "approve" else "⚠️"
    verdict = output.verdict.replace("_", " ").title()
    lines = [f"## Semantic Review\n\n{output.summary}\n\n**{icon} Verdict: {verdict}**"]
    if mode == "pat":
        lines.append(_COMMENT_ONLY_NOTE)
    for comment in fallback:
        lines.append(f"\n---\n`{comment.file}` line {comment.line}\n\n{comment.message}")
    if output.blocking_questions:
        lines += ["\n**Blocking questions:**", *[f"- {q}" for q in output.blocking_questions]]
    return "\n".join([*lines, f"\n{sign}"])


def _submit_review(repo: str, pr_number: int, headers: dict, payload: dict) -> None:
    resp = httpx.post(
        f"https://api.github.com/repos/{repo}/pulls/{pr_number}/reviews",
        headers=headers,
        json=payload,
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"PR review submission failed ({resp.status_code}): {resp.text[:500]}")
