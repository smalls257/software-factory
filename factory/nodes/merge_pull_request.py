"""Merge pull request node — merges PRs that passed classification without human review.

Converts the draft PR to ready-for-review, then merges it via the GitHub API.
If GitHub still requires an approving review, the PR is left open and the run ends with
pr_outcome "awaiting required human review" (not an error). Any other refusal (merge
conflicts, failing required checks) is an error so the run asks for help.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from factory.action_descriptor import ActionDescriptor
from factory.github_app import get_installation_token
from factory.github_identity import signature
from factory.nodes.merge_pull_request_v2 import merge_pull_request_node  # noqa: F401  (the frozen @2 ref resolves here)
from factory.nodes.merge_preconditions import merge_refusal_reason
from factory.nodes.merge_review_requirement import awaiting_review_comment, awaiting_review_patch, review_still_required
from factory.nodes._shared import timed
from factory.observability import observe_span
from factory.state import FactoryState

logger = logging.getLogger(__name__)

ACTION = ActionDescriptor(
    name="merge_pull_request",
    version=3,
    title="Merge pull request",
    description=(
        "Marks the draft pull request ready and merges it through the GitHub API with the configured merge strategy. Use when the pull request scored low risk and needs no human review. Leaves the pull request open, as an outcome rather than an error, when the repository requires an approving review that has not been given. Do not use when a person must approve first (wait_for_approval does that)."
    ),
    node_type="action",
    entry="merge_pull_request_v3_node",
    reads=(),
    writes=("pr_merged", "pr_merge_method", "pr_outcome", "error"),
    tags=("pipeline", "standard"),
    operation_summary="Attempts to merge the PR via GitHub API using the configured merge strategy. Writes pr_merged and pr_merge_method, or pr_outcome when a required human review is still missing.",
)


def merge_pull_request_v3_node(state: FactoryState) -> dict[str, Any]:
    with observe_span("merge_pull_request", "tool"), timed("merge_pull_request"):
        return _merge_impl(state)


def _merge_impl(state: FactoryState) -> dict[str, Any]:
    if reason := merge_refusal_reason(state):
        logger.error("merge_pull_request: cannot merge: %s", reason)
        return _refused(reason)
    pr_number = state["pr_number"]
    try:
        token = get_installation_token()
    except Exception as exc:
        logger.error("merge_pull_request: failed to get installation token: %s", exc)
        return _refused(f"GitHub auth failed: {exc}")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        return _merge_unless_review_pending(state, pr_number, headers, token)
    except RuntimeError as exc:
        return _refused(str(exc))


def _merge_unless_review_pending(state: FactoryState, pr_number: int, headers: dict, token: str) -> dict[str, Any]:
    repo = state["repo"]
    if _already_merged(repo, pr_number, headers):
        logger.info("merge_pull_request: PR #%s already merged on GitHub — skipping merge step", pr_number)
        return {"pr_merged": True, "pr_merge_method": "human"}
    _mark_ready_for_review(repo, pr_number, headers)
    if review_still_required(repo, pr_number, headers):
        return _await_human_review(repo, pr_number, headers, token)
    merge_resp = _squash_merge(state, pr_number, headers)
    if merge_resp.status_code in (200, 201):
        return _after_merge(state, pr_number, headers, token)
    if review_still_required(repo, pr_number, headers):
        return _await_human_review(repo, pr_number, headers, token)
    return _after_refusal(repo, pr_number, headers, merge_resp.text[:300], token)


def _already_merged(repo: str, pr_number: int, headers: dict) -> bool:
    """A person can merge on GitHub while the run is at the gate."""
    pr_resp = httpx.get(f"https://api.github.com/repos/{repo}/pulls/{pr_number}", headers=headers, timeout=10)
    return pr_resp.is_success and pr_resp.json().get("merged") is True


def _squash_merge(state: FactoryState, pr_number: int, headers: dict) -> httpx.Response:
    return httpx.put(
        f"https://api.github.com/repos/{state['repo']}/pulls/{pr_number}/merge",
        headers=headers,
        json=_squash_payload(state, pr_number, headers),
        timeout=30,
    )


def _squash_payload(state: FactoryState, pr_number: int, headers: dict) -> dict[str, str]:
    classification, risk_score = state.get("pr_classification", "needs_human_review"), state.get("pr_risk_score", 0.0)
    return {
        "merge_method": "squash",
        # GitHub refuses (409) when the head moved after scoring, so unreviewed commits cannot be merged.
        "sha": state["pr_scored_head_sha"],
        # GitHub titles a one-commit squash with that commit's message, which is the factory's
        # step tag ("[factory:commit_and_push]"); name the change the way a multi-commit squash would.
        "commit_title": f"{_pull_request_title(state['repo'], pr_number, headers)} (#{pr_number})",
        "commit_message": f"{_merged_how(state)}.\n\nClassification: {classification}\nRisk score: {risk_score:.0%}\n",
    }


def _pull_request_title(repo: str, pr_number: int, headers: dict) -> str:
    resp = httpx.get(f"https://api.github.com/repos/{repo}/pulls/{pr_number}", headers=headers, timeout=10)
    if not resp.is_success:
        raise RuntimeError(f"could not read pull request #{pr_number} to title its merge: HTTP {resp.status_code}")
    return resp.json()["title"]


def _merged_how(state: FactoryState) -> str:
    if state.get("approved_by_person") is True:
        return "Merged by Software Factory after a person approved it"
    return "Auto-merged by Software Factory"


def _await_human_review(repo: str, pr_number: int, headers: dict, token: str) -> dict[str, Any]:
    logger.info("merge_pull_request: PR #%s needs a GitHub review before it can merge — left open", pr_number)
    _post_comment(repo, pr_number, headers, awaiting_review_comment(signature("primary", token)))
    return awaiting_review_patch()


def _after_refusal(repo: str, pr_number: int, headers: dict, error: str, token: str) -> dict[str, Any]:
    logger.warning("merge_pull_request: GitHub refused to merge PR #%s: %s", pr_number, error)
    _post_merge_failed_comment(repo, pr_number, headers, error, signature("primary", token))
    return _refused(f"GitHub refused to merge PR #{pr_number}: {error}")


def _after_merge(state: FactoryState, pr_number: int, headers: dict, token: str) -> dict[str, Any]:
    repo, by_person = state["repo"], state.get("approved_by_person") is True
    logger.info("merge_pull_request: PR #%s merged successfully", pr_number)
    if not by_person:
        httpx.post(f"https://api.github.com/repos/{repo}/issues/{pr_number}/labels", headers=headers, json={"labels": ["auto-merged"]})
    _post_comment(repo, pr_number, headers, _merge_comment(state, signature("primary", token)))
    return {"pr_merged": True, "pr_merge_method": "human" if by_person else "auto"}


def _refused(reason: str) -> dict[str, Any]:
    # Version 1 left error unset, so the person asked to step in was never told why.
    return {"pr_merged": False, "error": f"merge_pull_request: {reason}"}


def _mark_ready_for_review(repo: str, pr_number: int, headers: dict) -> None:
    """Convert a draft PR to ready-for-review via GraphQL (REST API doesn't support this)."""
    pr_resp = httpx.get(f"https://api.github.com/repos/{repo}/pulls/{pr_number}", headers=headers)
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


def _merge_comment(state: FactoryState, sign: str) -> str:
    risk_score = state.get("pr_risk_score", 0.0)
    risk_label = "🟢 Low" if risk_score < 0.3 else "🟡 Medium" if risk_score < 0.6 else "🔴 High"
    reasons = state.get("pr_risk_reasons") or []
    reasons_md = "\n".join(f"- {r}" for r in reasons) if reasons else "- All checks passed"
    return (
        f"## {_merged_how(state)}\n\n"
        f"| Field | Value |\n"
        f"|-------|-------|\n"
        f"| **Classification** | `{state.get('pr_classification', 'needs_human_review')}` |\n"
        f"| **Risk score** | {risk_label} ({risk_score:.0%}) |\n\n"
        f"**Reasons:**\n{reasons_md}\n\n"
        f"{sign}"
    )


def _post_merge_failed_comment(repo: str, pr_number: int, headers: dict, error: str, sign: str) -> None:
    _post_comment(repo, pr_number, headers, (
        "## Auto-merge failed — human review required\n\n"
        "This PR passed risk classification but could not be automatically merged. "
        "Possible causes: branch protection rules, merge conflicts, or required status checks.\n\n"
        f"**Error:** `{error}`\n\n"
        f"{sign}"
    ))


def _post_comment(repo: str, pr_number: int, headers: dict, body: str) -> None:
    httpx.post(f"https://api.github.com/repos/{repo}/issues/{pr_number}/comments", headers=headers, json={"body": body})
