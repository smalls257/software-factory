"""Webhook handler tests.

Verifies that the /webhooks/github endpoint correctly:
- Rejects bad signatures
- Ignores irrelevant events
- Creates revision tasks for agent PRs with changes requested
- Does NOT create tasks for non-agent branches or unknown repos
"""

from __future__ import annotations

import time
import uuid

import pytest


# ── Helpers ───────────────────────────────────────────────────────────────────

def _pr_review_payload(
    repo: str,
    pr_number: int,
    pr_url: str,
    head_ref: str,
    reviewer: str = "human-reviewer",
    review_body: str = "Please address these issues.",
    state: str = "changes_requested",
) -> dict:
    return {
        "action": "submitted",
        "review": {
            "state": state,
            "body": review_body,
            "user": {"login": reviewer},
        },
        "pull_request": {
            "number": pr_number,
            "html_url": pr_url,
            "head": {"ref": head_ref},
        },
        "repository": {"full_name": repo},
    }


def _pr_opened_payload(
    repo: str,
    pr_number: int,
    pr_url: str,
    author: str = "dev",
    title: str = "Test PR",
    body: str = "",
) -> dict:
    return {
        "action": "opened",
        "pull_request": {
            "number": pr_number,
            "title": title,
            "body": body,
            "html_url": pr_url,
            "user": {"login": author},
        },
        "repository": {"full_name": repo},
    }


# ── Signature verification ────────────────────────────────────────────────────

def test_webhook_bad_signature_returns_401(client, webhook_secret):
    """Requests with an invalid signature are rejected."""
    if not webhook_secret:
        pytest.skip("E2E_WEBHOOK_SECRET not set — skipping signature test")

    r = client.post_webhook(
        "pull_request",
        _pr_opened_payload("example-org/test-repo", 1, "https://github.com/test/pull/1"),
        secret=webhook_secret,
        bad_signature=True,
    )
    assert r.status_code == 401, f"Expected 401, got {r.status_code}: {r.text[:200]}"


def test_webhook_valid_signature_accepted(client, webhook_secret):
    """Requests with a valid signature (or no secret configured) return 200."""
    if not webhook_secret:
        pytest.skip("E2E_WEBHOOK_SECRET not set — skipping signature test")

    r = client.post_webhook(
        "pull_request",
        _pr_opened_payload("example-org/unknown-repo", 1, "https://github.com/test/pull/1"),
        secret=webhook_secret,
    )
    assert r.status_code == 200, f"Expected 200, got {r.status_code}: {r.text[:200]}"


# ── Event filtering ───────────────────────────────────────────────────────────

def test_webhook_ignores_unknown_event(client):
    """Non-PR event types are silently ignored (200)."""
    r = client.post_webhook("push", {"ref": "refs/heads/main", "repository": {"full_name": "test/repo"}})
    assert r.status_code == 200


def test_webhook_ignores_pr_closed(client):
    """PR 'closed' action is ignored — only opened/reopened trigger reviews."""
    payload = {
        "action": "closed",
        "pull_request": {"number": 1, "html_url": "https://github.com/test/pull/1"},
        "repository": {"full_name": "example-org/test-repo"},
    }
    r = client.post_webhook("pull_request", payload)
    assert r.status_code == 200


def test_webhook_pr_opened_unknown_repo_returns_200(client):
    """PR opened for a repo not tracked by any project returns 200 without error."""
    r = client.post_webhook(
        "pull_request",
        _pr_opened_payload(
            "completely/unknown-repo",
            999,
            "https://github.com/completely/unknown-repo/pull/999",
        ),
    )
    assert r.status_code == 200, f"Expected 200, got {r.status_code}: {r.text[:200]}"


# ── PR review: revision task creation ────────────────────────────────────────

def test_pr_review_non_agent_branch_no_task(client):
    """Changes requested on a non-agent/ branch does NOT create a revision task."""
    run_id = uuid.uuid4().hex[:8]
    pr_url = f"https://github.com/example-org/test-repo/pull/{run_id}"

    tasks_before = client.list_tasks(createdBy="github_review")
    before_ids = {t["id"] for t in tasks_before}

    r = client.post_webhook(
        "pull_request_review",
        _pr_review_payload(
            repo="example-org/test-repo",
            pr_number=int(run_id[:4], 16) % 9999,
            pr_url=pr_url,
            head_ref="feature/manual-branch",  # no agent/ prefix
        ),
    )
    assert r.status_code == 200

    # Give the async handler a moment to process (it fires in background)
    time.sleep(2)

    tasks_after = client.list_tasks(createdBy="github_review")
    new_ids = {t["id"] for t in tasks_after} - before_ids
    assert len(new_ids) == 0, (
        f"Expected no new revision tasks for non-agent branch, "
        f"but {len(new_ids)} were created: {new_ids}"
    )


def test_pr_review_approved_no_task(client):
    """Approved review (not changes_requested) does NOT create a revision task."""
    run_id = uuid.uuid4().hex[:8]
    r = client.post_webhook(
        "pull_request_review",
        _pr_review_payload(
            repo="example-org/test-repo",
            pr_number=1,
            pr_url=f"https://github.com/example-org/test-repo/pull/{run_id}",
            head_ref="agent/task-123-some-task",
            state="approved",  # not changes_requested
        ),
    )
    assert r.status_code == 200
    # No task should be created — but we can't easily verify async side-effects
    # without a matching task+run in the DB. The coverage here is the 200 return.


def test_pr_review_agent_branch_missing_task_no_crash(client):
    """
    Changes requested on an agent/ branch where no matching task exists in the DB:
    endpoint returns 200 (logs a warning internally, doesn't create a task).
    """
    run_id = uuid.uuid4().hex[:8]
    pr_url = f"https://github.com/example-org/test-repo/pull/no-task-{run_id}"

    r = client.post_webhook(
        "pull_request_review",
        _pr_review_payload(
            repo="example-org/test-repo",
            pr_number=8888,
            pr_url=pr_url,
            head_ref=f"agent/task-{run_id}-no-matching-task",
        ),
    )
    assert r.status_code == 200, (
        f"Webhook returned {r.status_code} when no matching task exists. "
        f"Should return 200 and log a warning, not crash."
    )


@pytest.mark.live_only
def test_pr_review_creates_revision_task(client, tmp_task):
    """
    Full revision flow: given a completed task+run with a pr_url,
    a pull_request_review webhook creates a revision task with the correct
    source_branch, repo, and blueprint.

    Requires a running pipeline to have produced a completed run with pr_url.
    """
    # Wait for the tmp_task to reach a terminal state and have a run with pr_url
    terminal = {"Completed", "Failed", "Cancelled"}

    client.poll_until(
        lambda: t if (t := client.get_task(tmp_task["id"]))["status"] in terminal else None,
        timeout=300,
        desc=f"task {tmp_task['id']} reaches terminal state",
    )

    runs = client.list_runs(task_id=tmp_task["id"])
    pr_url = next((r["prUrl"] for r in runs if r.get("prUrl")), None)
    if not pr_url:
        pytest.skip("No PR URL found on completed run — pipeline didn't produce a PR")

    head_ref = f"agent/{tmp_task['id'][:8]}-test"
    repo = tmp_task["repo"]

    # Count tasks before
    before_tasks = client.list_tasks(createdBy="github_review")
    before_ids = {t["id"] for t in before_tasks}

    r = client.post_webhook(
        "pull_request_review",
        _pr_review_payload(
            repo=repo,
            pr_number=1,
            pr_url=pr_url,
            head_ref=head_ref,
        ),
    )
    assert r.status_code == 200

    # Poll for the revision task to appear (async creation)
    def revision_appeared():
        after = client.list_tasks(createdBy="github_review")
        new = [t for t in after if t["id"] not in before_ids]
        return new if new else None

    new_tasks = client.poll_until(revision_appeared, timeout=15, desc="revision task created")
    assert len(new_tasks) == 1, f"Expected 1 revision task, got {len(new_tasks)}"

    revision = new_tasks[0]
    assert revision["repo"] == repo
    assert "[Revision]" in revision["title"]
    assert revision["blueprint"] == tmp_task["blueprint"]

    # Clean up
    client.cancel_task(revision["id"])
