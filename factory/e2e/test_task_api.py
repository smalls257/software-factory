"""Task CRUD and field-storage tests.

Verifies that the orchestrator correctly stores and returns all task fields,
filters work, and state transitions behave as expected.
"""

from __future__ import annotations

import uuid



# ── Field storage ─────────────────────────────────────────────────────────────

def test_create_task_returns_id(client):
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=f"[E2E {run_id}] field storage test",
        repo="example-org/e2e-test-target",
    )
    assert task["id"], "Task must have a non-empty id"
    assert task["status"] == "Queued"
    client.cancel_task(task["id"])


def test_create_task_stores_all_fields(client):
    """All fields posted to /api/tasks come back correctly on GET."""
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=f"[E2E {run_id}] verify field round-trip",
        repo="example-org/e2e-test-target",
        blueprint="default",
        title=f"[E2E {run_id}] round-trip",
        github_issue_number=42,
        created_by="e2e_test",
    )
    task_id = task["id"]
    try:
        got = client.get_task(task_id)
        assert got["repo"] == "example-org/e2e-test-target"
        assert got["blueprint"] == "default"
        assert got["title"] == f"[E2E {run_id}] round-trip"
        assert got["githubIssueNumber"] == 42, (
            f"githubIssueNumber not stored — got {got.get('githubIssueNumber')!r}. "
            "Check CreateTaskCommand handler and DB schema."
        )
        assert got["createdBy"] == "e2e_test"
        assert got["status"] == "Queued"
    finally:
        client.cancel_task(task_id)


def test_create_task_with_project_link(client, tmp_project):
    """Task created with projectId is linked to the project."""
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=f"[E2E {run_id}] project link test",
        repo="example-org/e2e-test-target",
        project_id=tmp_project["id"],
    )
    try:
        got = client.get_task(task["id"])
        assert got["projectId"] == tmp_project["id"], (
            f"projectId not stored — got {got.get('projectId')!r}"
        )
    finally:
        client.cancel_task(task["id"])


def test_task_appears_in_list(client):
    """Newly created task shows up in the task list."""
    run_id = uuid.uuid4().hex[:8]
    title = f"[E2E {run_id}] list visibility"
    task = client.create_task(
        description=title,
        repo="example-org/e2e-test-target",
        title=title,
    )
    try:
        tasks = client.list_tasks()
        ids = [t["id"] for t in tasks]
        assert task["id"] in ids, f"Task {task['id']} not found in list"
    finally:
        client.cancel_task(task["id"])


# ── List filtering ─────────────────────────────────────────────────────────────

def test_list_filter_by_status(client):
    """status= filter only returns tasks with that status."""
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=f"[E2E {run_id}] status filter test",
        repo="example-org/e2e-test-target",
    )
    try:
        queued = client.list_tasks(status="Queued")
        ids = [t["id"] for t in queued]
        assert task["id"] in ids
        for t in queued:
            assert t["status"] == "Queued", f"Filter returned non-Queued task: {t['status']}"
    finally:
        client.cancel_task(task["id"])


def test_list_filter_by_project(client, tmp_project):
    """projectId= filter only returns tasks for that project."""
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=f"[E2E {run_id}] project filter test",
        repo="example-org/e2e-test-target",
        project_id=tmp_project["id"],
    )
    try:
        filtered = client.list_tasks(projectId=tmp_project["id"])
        ids = [t["id"] for t in filtered]
        assert task["id"] in ids
        for t in filtered:
            assert t["projectId"] == tmp_project["id"], (
                f"Filter returned task with wrong projectId: {t['projectId']}"
            )
    finally:
        client.cancel_task(task["id"])


# ── Cancellation ─────────────────────────────────────────────────────────────

def test_cancel_queued_task(client):
    """Cancelling a queued task changes its status to Cancelled."""
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=f"[E2E {run_id}] cancel test",
        repo="example-org/e2e-test-target",
    )
    client.cancel_task(task["id"])
    got = client.get_task(task["id"])
    assert got["status"] == "Cancelled", (
        f"Expected Cancelled, got {got['status']}"
    )


def test_cancel_nonexistent_task_returns_404(client):
    """Cancelling a task that doesn't exist returns 404, not 500."""
    fake_id = str(uuid.uuid4())
    r = client.raw_post(f"/api/tasks/{fake_id}", headers={})  # wrong method — use delete
    # Use session directly
    r = client._s.delete(f"{client.base}/api/tasks/{fake_id}", timeout=5)
    assert r.status_code == 404, f"Expected 404, got {r.status_code}"


# ── Validation ───────────────────────────────────────────────────────────────

def test_create_task_missing_repo_returns_400(client):
    """Missing required repo field returns 400, not 500."""
    r = client._s.post(
        f"{client.base}/api/tasks",
        json={"description": "test", "blueprint": "default"},
        timeout=5,
    )
    assert r.status_code == 400, f"Expected 400, got {r.status_code}: {r.text[:200]}"


def test_create_task_missing_description_returns_400(client):
    """Missing required description field returns 400."""
    r = client._s.post(
        f"{client.base}/api/tasks",
        json={"repo": "example-org/test", "blueprint": "default"},
        timeout=5,
    )
    assert r.status_code == 400, f"Expected 400, got {r.status_code}: {r.text[:200]}"
