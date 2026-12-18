"""Posts the reviewer agent's verdict on the pull request and records it for the loop.

Violation prevented: Silent Fallback. The verdict decides whether code merges, so a
missing report, a question from the reviewer, or a refused GitHub call is an error here,
never an approval and never a quiet log line.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import ValidationError

from factory.action_descriptor import ActionDescriptor
from factory.github_app import get_installation_token
from factory.nodes._shared import timed
from factory.nodes._shared import run_in_sandbox
from factory.nodes.review_submission import post_review
from factory.observability import observe_span
from factory.schemas.reviewer_output import ReviewerOutput
from factory.state import FactoryState, ReviewFinding

logger = logging.getLogger(__name__)

ACTION = ActionDescriptor(
    name="post_review_verdict",
    version=1,
    title="Post review verdict",
    description=(
        "Submits the reviewer agent's verdict as a GitHub review (approve or request changes, with line "
        "comments) and records whether it passed. Use when a reviewer agent has just finished on an open "
        "pull request. Do not use to run the review itself; the reviewer agent does that."
    ),
    node_type="action",
    entry="post_review_verdict_node",
    reads=("agent_report", "repo", "pr_number", "workspace"),
    writes=("review_passed", "review_summary", "review_findings", "error"),
    tags=("pipeline", "review"),
)


def post_review_verdict_node(state: FactoryState) -> dict[str, Any]:
    with observe_span("post_review_verdict", "tool"), timed("post_review_verdict"):
        try:
            output = ReviewerOutput.model_validate(state.get("agent_report") or {})
        except ValidationError as exc:
            return _not_passed(f"post_review_verdict: the reviewer left no usable verdict: {exc}")
        return _post_and_record(state, output)


def _post_and_record(state: FactoryState, output: ReviewerOutput) -> dict[str, Any]:
    repo, pr_number = state.get("repo"), state.get("pr_number")
    if not (repo and pr_number):
        return _not_passed("post_review_verdict: there is no open pull request to review")
    try:
        _submit(repo, pr_number, output, _head_sha(state))
    except Exception as exc:
        logger.exception("Could not post the review on PR #%s", pr_number)
        return _not_passed(f"post_review_verdict: GitHub did not accept the review: {exc}")
    if output.verdict == "needs_info":
        return {**_recorded(output), "error": "The reviewer needs answers: " + "; ".join(output.blocking_questions)}
    return _recorded(output)


def _head_sha(state: FactoryState) -> str:
    # The clone lives inside the sandbox; a Codespace has no copy on the worker host at all.
    workspace = state["workspace"]
    result = run_in_sandbox(["git", "-c", f"safe.directory={workspace}", "rev-parse", "HEAD"],
                            cwd=workspace, container_id=state.get("container_id"))
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(f"could not read the reviewed commit: {result.stderr.strip()}")
    return result.stdout.strip()


def _submit(repo: str, pr_number: int, output: ReviewerOutput, commit_sha: str) -> None:
    token = get_installation_token(identity="reviewer")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    post_review(
        repo, pr_number, output, headers,
        commit_sha=commit_sha, token=token,
    )


def _recorded(output: ReviewerOutput) -> dict[str, Any]:
    return {
        "review_passed": output.verdict == "approve",
        "review_summary": output.summary,
        "review_findings": [ReviewFinding(description=c.message, file=c.file, line=c.line, fix_by=c.fix_by) for c in output.comments],
    }


def _not_passed(error: str) -> dict[str, Any]:
    return {"review_passed": False, "error": error}
