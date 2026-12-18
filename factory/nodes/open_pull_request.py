"""PR creation node — gates on prior factory commits, then opens/updates a GitHub PR.

Committing itself is the commit node's (factory/nodes/commit.py) job, not
this one's — see _has_factory_commits below.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from factory.action_descriptor import ActionDescriptor
from factory.git_client import changed_files, commit_log, diff_stat, run_git
from factory.github_app import get_installation_token
from factory.github_client import GitHubClient
from factory.nodes._shared import timed
from factory.nodes.publish_failed_work import FAILED_LABEL
from factory.observability import observe_span
from factory.pull_request_title import title_from_task
from factory.state import FactoryState

logger = logging.getLogger(__name__)

ACTION = ActionDescriptor(
    name="open_pull_request",
    version=1,
    title="Open pull request",
    description=(
        "Opens a pull request for the run's branch, or updates the one that exists. Use when the branch has been pushed and the work is ready for review. Do not use to push commits (commit_and_push does that) or to publish work that failed (publish_failed_work does that)."
    ),
    node_type="action",
    entry="open_pull_request_node",
    reads=("repo", "branch", "workspace", "task", "start_ms"),
    writes=("pr_url", "pr_number", "error"),
    tags=("pipeline", "standard"),
    operation_summary="Creates or updates a GitHub pull request from the working branch. Uses the git log to generate the PR title and body. Writes pr_url and pr_number.",
)


def open_pull_request_node(state: FactoryState) -> dict[str, Any]:
    """Gate on a prior factory commit existing, then create or update a GitHub PR."""
    with observe_span("open_pull_request", "tool"), timed("open_pull_request"):
        return _pr_impl(state)


def _pr_impl(state: FactoryState) -> dict[str, Any]:
    repo = state["repo"]
    branch = state["branch"]
    logger.info("Running PR node: repo=%s branch=%s workspace=%s", repo, branch, state["workspace"])

    try:
        token = get_installation_token()
    except Exception as exc:
        logger.error("Failed to get installation token: %s", exc)
        return {"error": f"GitHub App auth failed: {exc}"}

    if not _has_factory_commits(state):
        return {"error": "Coder produced no source changes — nothing to commit. "
                "Check the coder agent logs for the root cause."}

    client = GitHubClient(token)
    pr_context = _gather_pr_context(state)
    result = _create_or_update_pr(client, repo, state, branch, pr_context["body"])
    if "error" in result:
        return result

    pr_url, pr_number = result["pr_url"], result["pr_number"]
    _post_pr_artifacts(client, repo, pr_number, pr_url, state)
    return {"pr_url": pr_url, "pr_number": pr_number}


def _has_factory_commits(state: FactoryState) -> bool:
    # Coupling: this grep depends on the literal `[factory:` prefix that
    # commit_and_push (factory/nodes/_shared.py) writes into every commit
    # message — see factory/nodes/commit.py for the node that produces it.
    log = run_git(
        ["git", "log", "HEAD", "--oneline", "--grep=\\[factory:", "-1"],
        state["workspace"],
        container_id=state.get("container_id"),
    )
    if not log.strip():
        logger.error("No factory commits found on branch %s", state["branch"])
        return False
    return True


def _gather_pr_context(state: FactoryState) -> dict:
    workspace = state["workspace"]
    container_id = state.get("container_id")
    files = changed_files(workspace, "main", container_id=container_id)
    stat = diff_stat(workspace, "main", container_id=container_id)
    commits = commit_log(workspace, "main", container_id=container_id)
    body = _format_pr_description(state, files=files, stat=stat, commits=commits)
    return {"body": body}


def _create_or_update_pr(
    client: GitHubClient, repo: str, state: FactoryState, branch: str, pr_body: str,
) -> dict[str, Any]:
    title = f"[Agent] feat: {title_from_task(state['task'])}"

    try:
        pr_data = client.create_pr(repo, title=title, head=branch, base="main", body=pr_body)
        logger.info("PR created: %s", pr_data["html_url"])
        return {"pr_url": pr_data["html_url"], "pr_number": pr_data["number"]}
    except Exception as exc:
        return _handle_pr_creation_error(client, repo, branch, title, pr_body, exc)


def _handle_pr_creation_error(
    client: GitHubClient, repo: str, branch: str, title: str, pr_body: str, exc: Exception,
) -> dict[str, Any]:
    resp = getattr(exc, "response", None)
    if resp is None or resp.status_code != 422:
        raise exc
    gh_error = _parse_gh_error(resp)
    logger.warning("PR creation 422: %s", gh_error)
    if "No commits between" in gh_error:
        return {"error": f"PR creation failed — no commits between base and head: {gh_error}"}
    if "body is too long" in gh_error:
        return {"error": f"PR creation failed — body too long ({len(pr_body)} chars): {gh_error}"}
    return _reopen_existing_pr(client, repo, branch, title, pr_body)


def _reopen_existing_pr(
    client: GitHubClient, repo: str, branch: str, title: str, pr_body: str,
) -> dict[str, Any]:
    owner = repo.split("/")[0]
    prs = client.list_prs(repo, head=f"{owner}:{branch}", state="all")
    if not prs:
        return {"error": f"PR creation failed (422) and no existing PR found for branch {branch}"}
    pr_data = prs[0]
    patch_fields: dict[str, Any] = {"title": title, "body": pr_body}
    if pr_data["state"] == "closed":
        patch_fields["state"] = "open"
    updated = client.update_pr(repo, pr_data["number"], **patch_fields)
    # An earlier run may have failed on this branch; this one got as far as a finished change.
    client.remove_label(repo, pr_data["number"], FAILED_LABEL)
    logger.info("PR #%s body refreshed (%d chars)", pr_data["number"], len(pr_body))
    return {"pr_url": updated["html_url"], "pr_number": updated["number"]}


def _post_pr_artifacts(
    client: GitHubClient, repo: str, pr_number: int, pr_url: str, state: FactoryState,
) -> None:
    client.add_labels(repo, pr_number, ["agent-generated"])

    github_issue_number = state.get("github_issue_number")
    if github_issue_number:
        try:
            client.post_issue_comment(
                repo, github_issue_number,
                f"🤖 **PR opened:** {pr_url}\n\n"
                "This PR implements this issue and will close it automatically when merged.",
            )
        except Exception as exc:
            # Issue comments are informational — a failure must not abort the run.
            logger.warning("Failed to comment on issue #%s: %s", github_issue_number, exc)


def _format_pr_description(
    state: FactoryState,
    *,
    files: list[str],
    stat: str,
    commits: str,
) -> str:
    task_text = state["task"]
    if len(task_text) > 2000:
        task_text = task_text[:2000] + "\n… (truncated)"
    closes_line = f"Closes #{state.get('github_issue_number')}\n\n" if state.get("github_issue_number") else ""
    return _assemble_body(
        _format_changes_section(files, stat, commits),
        _format_testing_section(state),
        _format_review_section(state),
        _format_metadata_section(state),
        task_text,
        closes_line,
    )


def _assemble_body(
    changes: str, testing: str, review: str, metadata: str, task_text: str, closes_line: str,
) -> str:
    body = (
        f"## What changed\n\n{changes}\n\n"
        f"## Why\n\n{task_text}\n\n{closes_line}"
        f"## Gate checks\n\n{testing}\n\n"
        f"## Semantic review\n\n{review}\n\n"
        f"## Agent metadata\n\n{metadata}\n\n"
        "> :robot: Generated by Software Factory\n"
    )
    if len(body) > 65000:
        body = body[:65000] + "\n\n… _(body truncated — see run output for full details)_\n"
    return body


def _format_changes_section(files: list[str], stat: str, commits: str) -> str:
    section = "\n".join(_file_group_lines(files)) or "_No files detected_"
    if stat:
        section += f"\n\n`{stat.splitlines()[-1].strip()}`"
    if commits:
        section += "\n\n**Commits**\n" + "\n".join(f"- {line}" for line in commits.splitlines())
    return section


def _file_group_lines(files: list[str]) -> list[str]:
    src = [f for f in files if f.startswith("src/")]
    tests = [f for f in files if "test" in f.lower() or "spec" in f.lower()]
    other = [f for f in files if f not in src and f not in tests]
    lines: list[str] = []
    for label, group in [("Source", src), ("Tests", tests), ("Other", other)]:
        if group:
            lines.append(f"**{label}** ({len(group)} file{'s' if len(group) != 1 else ''})")
            lines.extend(f"  - `{f}`" for f in group)
    return lines


def _format_testing_section(state: FactoryState) -> str:
    test_summary = state.get("test_summary") or "passed"
    gate_checks = [
        c.model_dump() if hasattr(c, "model_dump") else c
        for c in (state.get("gate_checks") or [])
    ]
    if gate_checks:
        rows = "\n".join(
            f"| `{c['name']}` | {'✅' if c.get('passed', True) else '❌'} "
            f"{c.get('summary', 'Passed' if c.get('passed', True) else 'Failed')} |"
            for c in gate_checks
        )
        section = f"| Check | Result |\n|-------|--------|\n{rows}"
    else:
        section = f"| Check | Result |\n|-------|--------|\n| Gate | ✅ {test_summary} |"

    gate_failures = [
        f.model_dump() if hasattr(f, "model_dump") else f
        for f in (state.get("gate_failures") or [])
    ]
    if gate_failures:
        section += _format_retry_history(gate_failures)
    return section


def _format_retry_history(failures: list[dict]) -> str:
    lines = ["\n\n**Retry history**\n"]
    for f in failures:
        check = f.get("check", "unknown")
        att = f.get("attempt", "?")
        err = (f.get("error") or "").strip()
        if len(err) > 800:
            err = err[:800] + "\n… (truncated)"
        lines.append(f"<details><summary>Attempt {att} — `{check}` failed</summary>\n\n```\n{err}\n```\n</details>")
    return "\n".join(lines)


def _format_review_section(state: FactoryState) -> str:
    findings = [
        f.model_dump() if hasattr(f, "model_dump") else f
        for f in (state.get("review_findings") or [])
    ]
    if not findings:
        return "**Result:** ✅ Passed\n**Findings:** 0"
    return f"**Result:** ⚠️ Review flagged issues\n**Findings:** {len(findings)} (see inline comments)"


def _format_metadata_section(state: FactoryState) -> str:
    attempt = state.get("attempt", 1)
    duration_ms = state.get("total_duration_ms") or (
        (time.monotonic_ns() // 1_000_000) - state["start_ms"]
        if state.get("start_ms") else 0
    )
    return (
        f"| Field | Value |\n"
        f"|-------|-------|\n"
        f"| **Story** | #{state.get('task_id') or 'N/A'} |\n"
        f"| **Branch** | `{state.get('branch', 'N/A')}` |\n"
        f"| **Attempts:** {attempt} | |\n"
        f"| **Total duration** | {_format_duration(duration_ms)} |\n"
        f"| **Trace ID** | `{state.get('trace_id') or 'N/A'}` |"
    )


def _parse_gh_error(response) -> str:
    """Extract a readable error message from a GitHub API error response."""
    try:
        body = response.json()
        msg = body.get("message", "")
        errors = body.get("errors", [])
        details = "; ".join(e.get("message", str(e)) for e in errors if isinstance(e, dict))
        return f"{msg}: {details}" if details else msg
    except (json.JSONDecodeError, AttributeError):
        return response.text[:300]


def _format_duration(ms: int) -> str:
    if ms < 1000:
        return f"{ms}ms"
    seconds = ms / 1000
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes}m {secs}s"
