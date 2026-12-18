"""The GitHub side of publish_failed_work: the draft pull request, its label and its failure report."""

from __future__ import annotations

import httpx

from factory.pull_request_title import title_from_task
from factory.result import Err, Ok, Result
from factory.state import FactoryState

FAILED_LABEL = "agent-failed"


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


def open_draft_pr(state: FactoryState, token: str) -> Result[None]:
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
