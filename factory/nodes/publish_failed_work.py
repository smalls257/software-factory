"""Publish failed work: push the branch, open a draft PR labeled agent-failed, and say so when that fails."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
from typing import Any

import httpx

from factory.action_descriptor import ActionDescriptor
from factory.agent_workspace.dispatcher import CONTAINER_WORKSPACE
from factory.github_app import get_installation_token
from factory.github_identity import commit_identity_args
from factory.nodes._shared import run_in_sandbox
from factory.observability import observe_span
from factory.pull_request_title import title_from_task
from factory.result import Err, Ok, Result
from factory.state import FactoryState, RunStatus

logger = logging.getLogger(__name__)

FAILED_LABEL = "agent-failed"

ACTION = ActionDescriptor(
    name="publish_failed_work",
    version=1,
    title="Publish failed work",
    description=(
        "Pushes the run's branch and opens a draft pull request labeled agent-failed, "
        "with a failure report, so a person can pick up the work. "
        "Use when a run has exhausted its attempts and the partial work should be handed to a person. "
        "Do not use to open a pull request for passing work (open_pull_request does that)."
    ),
    node_type="action",
    entry="publish_failed_work_node",
    writes=("status", "error"),
    tags=("pipeline", "standard"),
    operation_summary=(
        "Terminal node. Commits and force-pushes the working tree, opens or updates a draft PR, "
        "and marks the run failed. Sets error when the draft PR could not be published."
    ),
)

# What the git and GitHub calls raise for an environmental failure. A KeyError or
# TypeError from a malformed response is a programmer error and must propagate.
_PUBLISH_FAILURES = (httpx.HTTPError, OSError, json.JSONDecodeError)


def _run(cmd: list[str], cwd: str, container_id: str | None = None) -> subprocess.CompletedProcess[str]:
    """Git runs where the clone is. For a Codespace the sandbox holds the only copy."""
    root = CONTAINER_WORKSPACE if container_id else cwd
    if cmd[0] == "git":
        cmd = ["git", "-c", f"safe.directory={root}", *cmd[1:]]
    if container_id:
        return run_in_sandbox(cmd, cwd=cwd, container_id=container_id)
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)


def _format_failure_report(state: FactoryState) -> str:
    attempt = state.get("attempt", 1)
    return (
        f"## Agent Failure Report\n\n"
        f"**Story:** #{state.get('task_id', 'N/A')} — {state['task']}\n"
        f"**Failure type:** {'Test/Build Failure' if not state.get('review_passed') and state.get('gate_passed') else 'Gate Failure'}\n"
        f"**Attempts used:** {attempt}\n\n"
        f"### Last error\n"
        f"```\n{state.get('error', 'No error details available')}\n```\n\n"
        f"### Langfuse trace\n"
        f"{state.get('trace_id', 'N/A')}\n"
    )


def publish_failed_work_node(state: FactoryState) -> FactoryState:
    """Push branch, open draft PR with agent-failed label, notify."""
    with observe_span("publish_failed_work", "tool"):
        outcome = _publish(state)
    _notify_failure(state)
    return state.model_copy(update=_failed_patch(state, outcome))


def _failed_patch(state: FactoryState, outcome: Result[None]) -> dict[str, Any]:
    patch: dict[str, Any] = {"status": RunStatus.FAILED}
    if isinstance(outcome, Err):
        original = state.get("error")
        reason = f"publish_failed_work could not publish: {outcome.error}"
        patch["error"] = f"{reason}\n{original}" if original else reason
    return patch


def _publish(state: FactoryState) -> Result[None]:
    try:
        token = get_installation_token()
    except (RuntimeError, httpx.HTTPError) as exc:
        return _report_failure(state, "get_token", f"{type(exc).__name__}: {exc}")
    # An unpushed branch must stop here: an existing PR would otherwise be updated
    # and reported as published while it still shows the old commits.
    if push_error := _push_branch(state, token):
        return _report_failure(state, "push_branch", push_error)
    try:
        result = _open_draft_pr(state, token)
    except _PUBLISH_FAILURES as exc:
        return _report_failure(state, "open_draft_pr", f"{type(exc).__name__}: {exc}")
    return _report_failure(state, "open_draft_pr", result.error) if isinstance(result, Err) else result


def _report_failure(state: FactoryState, step: str, reason: str) -> Err:
    logger.error("Failed to publish work: repo=%s branch=%s step=%s: %s", state["repo"], state["branch"], step, reason)
    return Err(f"{step}: {reason}")


def _push_branch(state: FactoryState, token: str) -> str | None:
    """Commit what is there and push it. Returns why the push failed, or None."""
    workspace, container_id = state["workspace"], state.get("container_id")
    if not container_id and not os.path.isdir(workspace):
        # The run failed before it cloned, so there is no work to push.
        logger.info("publish_failed_work: no clone at %s, nothing to push", workspace)
        return None
    if commit_error := _commit_unfinished_work(workspace, container_id, state["task"]):
        return commit_error
    # The token in the clone's own remote is the one the run started with, and it can have expired.
    remote = f"https://x-access-token:{token}@github.com/{state['repo']}.git"
    push = _run(["git", "-c", "credential.helper=", "push", "--force", remote, state["branch"]], cwd=workspace, container_id=container_id)
    return None if push.returncode == 0 else _without_credentials(push.stderr.strip() or f"exit {push.returncode}")


def _commit_unfinished_work(workspace: str, container_id: str | None, task: str) -> str | None:
    """Returns why the work could not be committed, or None. A clean tree is not a failure."""
    staged = _run(["git", "add", "."], cwd=workspace, container_id=container_id)
    if staged.returncode != 0:
        return staged.stderr.strip()
    if not _run(["git", "status", "--porcelain"], cwd=workspace, container_id=container_id).stdout.strip():
        return None
    identity = commit_identity_args()
    commit = _run(["git", *identity, "commit", "-m", f"wip: agent failed — {task}"], cwd=workspace, container_id=container_id)
    return None if commit.returncode == 0 else commit.stderr.strip() or f"commit exit {commit.returncode}"


def _without_credentials(text: str) -> str:
    """git prints the remote URL, which can carry the token, and this text reaches the UI and the PR."""
    return re.sub(r"://[^@/\s]+@", "://***@", text)


def _open_draft_pr(state: FactoryState, token: str) -> Result[None]:
    repo, branch = state["repo"], state["branch"]
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    report = _format_failure_report(state)
    title = f"[Agent - Failed] {title_from_task(state['task'])}"
    response = httpx.post(
        f"https://api.github.com/repos/{repo}/pulls",
        headers=headers,
        json={"title": title, "body": report, "head": branch, "base": "main", "draft": True},
    )
    if response.status_code == 422:
        pr_number = _update_existing_pr(repo, branch, headers, title, report)
        if pr_number is None:
            return Err(f"no open pull request for branch {branch} (it may have no commits ahead of main)")
    else:
        response.raise_for_status()
        pr_number = response.json()["number"]
    _label_and_comment(repo, pr_number, headers, report)
    return Ok(None)


def _update_existing_pr(repo: str, branch: str, headers: dict, title: str, report: str) -> int | None:
    existing = httpx.get(
        f"https://api.github.com/repos/{repo}/pulls",
        headers=headers,
        params={"head": f"{repo.split('/')[0]}:{branch}", "state": "open"},
    )
    existing.raise_for_status()
    prs = existing.json()
    if not prs:
        return None
    pr_number = prs[0]["number"]
    updated = httpx.patch(
        f"https://api.github.com/repos/{repo}/pulls/{pr_number}",
        headers=headers,
        json={"title": title, "body": report},
    )
    updated.raise_for_status()
    return pr_number


def _label_and_comment(repo: str, pr_number: int, headers: dict, report: str) -> None:
    base = f"https://api.github.com/repos/{repo}/issues/{pr_number}"
    httpx.post(f"{base}/labels", headers=headers, json={"labels": [FAILED_LABEL]})
    httpx.post(f"{base}/comments", headers=headers, json={"body": report})


def _notify_failure(state: FactoryState) -> None:
    # Slack is not wired yet; the warning is the only notification channel.
    attempt = state.get("attempt", 1)
    logger.warning(
        "SLACK STUB: Agent failed on #%s — %r. Failure: %s (attempts used: %d)",
        state.get("task_id", "?"), state["task"], state.get("error", "unknown"), attempt,
    )
