"""Merge pull request, as published at version 2. Frozen: loops pinned to @2 have no edge for a newer outcome.

The current version lives in merge_pull_request.py; this file must keep behaving exactly as published.

Known limitation, kept on purpose: @2 sends no head sha, so a push between scoring and merging is not refused.
Only @3 pins the merge (and refuses to run without a scored sha); move any loop still pinned to @2 to @3.

Merge pull request node — merges PRs that passed classification without human review.

Converts the draft PR to ready-for-review, then merges it via the GitHub API.
On merge failure (e.g. branch protection rules, merge conflicts), falls back
to the wait_for_approval by returning pr_merged=False.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from factory.github_app import get_installation_token
from factory.nodes._shared import timed
from factory.observability import observe_span
from factory.state import FactoryState

logger = logging.getLogger(__name__)

def merge_pull_request_node(state: FactoryState) -> dict[str, Any]:
    with observe_span("merge_pull_request", "tool"), timed("merge_pull_request"):
        return _merge_impl(state)


def _merge_impl(state: FactoryState) -> dict[str, Any]:
    repo = state["repo"]
    pr_number = state.get("pr_number")
    classification = state.get("pr_classification", "needs_human_review")
    risk_score = state.get("pr_risk_score", 0.0)
    risk_reasons = state.get("pr_risk_reasons") or []
    approved_by_person = state.get("approved_by_person") is True
    merged_how = "Merged by Software Factory after a person approved it" if approved_by_person else "Auto-merged by Software Factory"

    if not pr_number:
        logger.error("merge_pull_request: no pr_number in state")
        return _refused("there is no pull request to merge")

    try:
        token = get_installation_token()
    except Exception as exc:
        logger.error("merge_pull_request: failed to get installation token: %s", exc)
        return _refused(f"GitHub App auth failed: {exc}")

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }

    # Check if the PR was already merged (e.g. race between UI approval and direct GitHub merge).
    pr_resp = httpx.get(
        f"https://api.github.com/repos/{repo}/pulls/{pr_number}",
        headers=headers,
        timeout=10,
    )
    if pr_resp.is_success and pr_resp.json().get("merged"):
        logger.info("merge_pull_request: PR #%s already merged on GitHub — skipping merge step", pr_number)
        return {"pr_merged": True, "pr_merge_method": "human"}

    # 1. Convert draft → ready for review
    _mark_ready_for_review(repo, pr_number, headers)

    # 2. Attempt squash merge
    merge_resp = httpx.put(
        f"https://api.github.com/repos/{repo}/pulls/{pr_number}/merge",
        headers=headers,
        json={
            "merge_method": "squash",
            "commit_message": (
                f"{merged_how}.\n\n"
                f"Classification: {classification}\n"
                f"Risk score: {risk_score:.0%}\n"
            ),
        },
        timeout=30,
    )

    if merge_resp.status_code not in (200, 201):
        error = merge_resp.text[:300]
        logger.warning(
            "merge_pull_request: merge failed (HTTP %d) for PR #%s — falling back to wait_for_approval: %s",
            merge_resp.status_code, pr_number, error,
        )
        # Post a comment explaining why human review is now needed
        _post_merge_failed_comment(repo, pr_number, headers, error)
        return _refused(f"GitHub refused to merge PR #{pr_number}: {error}")

    logger.info("merge_pull_request: PR #%s merged successfully", pr_number)

    if not approved_by_person:
        httpx.post(
            f"https://api.github.com/repos/{repo}/issues/{pr_number}/labels",
            headers=headers,
            json={"labels": ["auto-merged"]},
        )
    _post_merge_comment(repo, pr_number, headers, merged_how, classification, risk_score, risk_reasons)
    return {"pr_merged": True, "pr_merge_method": "human" if approved_by_person else "auto"}


def _refused(reason: str) -> dict[str, Any]:
    # Version 1 left error unset, so the person asked to step in was never told why.
    return {"pr_merged": False, "error": f"merge_pull_request: {reason}"}


def _mark_ready_for_review(repo: str, pr_number: int, headers: dict) -> None:
    """Convert a draft PR to ready-for-review via GraphQL (REST API doesn't support this)."""
    # First get the PR node ID
    pr_resp = httpx.get(
        f"https://api.github.com/repos/{repo}/pulls/{pr_number}",
        headers=headers,
    )
    if not pr_resp.is_success:
        logger.warning("merge_pull_request: could not fetch PR data to check draft status")
        return

    pr_data = pr_resp.json()
    if not pr_data.get("draft", False):
        return  # Already ready

    node_id = pr_data.get("node_id")
    if not node_id:
        return

    graphql_resp = httpx.post(
        "https://api.github.com/graphql",
        headers=headers,
        json={
            "query": """
                mutation MarkReadyForReview($pullRequestId: ID!) {
                    markPullRequestReadyForReview(input: {pullRequestId: $pullRequestId}) {
                        pullRequest { isDraft }
                    }
                }
            """,
            "variables": {"pullRequestId": node_id},
        },
        timeout=15,
    )
    if not graphql_resp.is_success:
        logger.warning(
            "merge_pull_request: could not mark PR #%d ready for review: %s",
            pr_number, graphql_resp.text[:200],
        )


def _post_merge_comment(
    repo: str,
    pr_number: int,
    headers: dict,
    merged_how: str,
    classification: str,
    risk_score: float,
    reasons: list[str],
) -> None:
    risk_label = "🟢 Low" if risk_score < 0.3 else "🟡 Medium" if risk_score < 0.6 else "🔴 High"
    reasons_md = "\n".join(f"- {r}" for r in reasons) if reasons else "- All checks passed"

    body = (
        f"## {merged_how}\n\n"
        f"| Field | Value |\n"
        f"|-------|-------|\n"
        f"| **Classification** | `{classification}` |\n"
        f"| **Risk score** | {risk_label} ({risk_score:.0%}) |\n\n"
        f"**Reasons:**\n{reasons_md}\n\n"
        f"> 🤖 [software-factory-agents](https://github.com/apps/software-factory-agents)"
    )
    httpx.post(
        f"https://api.github.com/repos/{repo}/issues/{pr_number}/comments",
        headers=headers,
        json={"body": body},
    )


def _post_merge_failed_comment(
    repo: str,
    pr_number: int,
    headers: dict,
    error: str,
) -> None:
    body = (
        "## Auto-merge failed — human review required\n\n"
        "This PR passed risk classification but could not be automatically merged. "
        "Possible causes: branch protection rules, merge conflicts, or required status checks.\n\n"
        f"**Error:** `{error}`\n\n"
        "> 🤖 [software-factory-agents](https://github.com/apps/software-factory-agents)"
    )
    httpx.post(
        f"https://api.github.com/repos/{repo}/issues/{pr_number}/comments",
        headers=headers,
        json={"body": body},
    )
