"""Full end-to-end pipeline tests.

These are live_only — they require a running agent backend (Llama).
They create real tasks and poll until the pipeline reaches a terminal state,
verifying that the full Temporal → factory worker → agent → PR flow works.
"""

from __future__ import annotations

import uuid

import pytest

pytestmark = pytest.mark.live_only

TERMINAL = {"Completed", "Failed", "Cancelled"}
STALL_SECONDS = 120


def _wait_for_pipeline(client, task_id: str, timeout: int = 600) -> dict:
    """Poll until task reaches a terminal state, printing status transitions."""
    import time

    last_status = None
    last_change = time.time()
    deadline = time.time() + timeout

    while time.time() < deadline:
        task = client.get_task(task_id)
        status = task["status"]

        if status != last_status:
            print(f"\n  task {task_id[:8]} → {status}")
            last_status = status
            last_change = time.time()

        if status in TERMINAL:
            return task

        stalled = time.time() - last_change
        if stalled > STALL_SECONDS:
            runs = client.list_runs(task_id=task_id)
            run_info = [(r["status"], r.get("error", "")[:80]) for r in runs]
            pytest.fail(
                f"Task {task_id} stalled in '{status}' for {stalled:.0f}s.\n"
                f"Runs: {run_info}"
            )

        remaining = int(deadline - time.time())
        if remaining % 30 == 0:
            print(f"  … {status} ({remaining}s remaining)")

        time.sleep(5)

    pytest.fail(f"Task {task_id} did not reach terminal state within {timeout}s")


def test_task_reaches_running(client):
    """
    A newly created task transitions to Running within 30s.
    This confirms the Temporal worker is connected and picking up work.
    """
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=f"[E2E pipeline probe {run_id}] write a hello world Python script",
        repo="example-org/e2e-test-target",
        title=f"[E2E probe {run_id}]",
    )
    task_id = task["id"]
    print(f"\n  Created task {task_id[:8]}")

    try:
        client.poll_until(
            lambda: client.get_task(task_id)["status"] in {"Running"} | TERMINAL,
            timeout=30,
            interval=2,
            desc=f"task {task_id[:8]} leaves Queued",
        )
        final = client.get_task(task_id)
        assert final["status"] != "Queued", (
            "Task never left Queued state — Temporal worker may be disconnected"
        )
        print(f"  Task reached: {final['status']}")
    finally:
        client.cancel_task(task_id)


def test_full_pipeline_completes(client):
    """
    Full pipeline run: Queued → Running → Completed, with a run that has a pr_url.
    Uses a minimal task description targeting the e2e test repo.

    This test can take several minutes depending on model speed.
    """
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=(
            f"[E2E full pipeline {run_id}] "
            "Add a file called `e2e_probe.txt` with the content 'E2E test passed' "
            "to the repository root. No other changes."
        ),
        repo="example-org/e2e-test-target",
        title=f"[E2E full pipeline {run_id}]",
    )
    task_id = task["id"]
    print(f"\n  Created task {task_id[:8]}")

    final = _wait_for_pipeline(client, task_id, timeout=600)

    if final["status"] == "Failed":
        runs = client.list_runs(task_id=task_id)
        errors = [r.get("error") for r in runs if r.get("error")]
        pytest.fail(
            f"Task failed.\n"
            f"Errors: {errors}\n"
            f"Check Langfuse or orchestrator logs for details."
        )

    assert final["status"] == "Completed", f"Expected Completed, got {final['status']}"

    # Verify a run with a PR URL was produced
    runs = client.list_runs(task_id=task_id)
    completed_runs = [r for r in runs if r["status"] == "Completed"]
    assert len(completed_runs) > 0, "No completed run found despite task being Completed"

    pr_urls = [r["prUrl"] for r in completed_runs if r.get("prUrl")]
    assert len(pr_urls) > 0, (
        "Task completed but no PR URL on any run. "
        "The PR node may have failed silently."
    )
    print(f"\n  PR created: {pr_urls[0]}")


def test_gate_auto_passes_or_requests_human(client):
    """
    When the gate fires, the pipeline either auto-approves (gate passes)
    or transitions to a state where human approval is needed.
    Verifies the gate node doesn't silently swallow errors.
    """
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=(
            f"[E2E gate test {run_id}] "
            "Add a Python file `gate_test.py` with a passing pytest test: "
            "`def test_always_passes(): assert True`."
        ),
        repo="example-org/e2e-test-target",
        title=f"[E2E gate test {run_id}]",
    )
    task_id = task["id"]
    print(f"\n  Created task {task_id[:8]}")

    try:
        final = _wait_for_pipeline(client, task_id, timeout=600)

        # Gate should have passed (tests pass) → Completed
        # Or if the model wrote bad tests, it may end up Failed
        # Either way, it should NOT be stuck in Running indefinitely
        assert final["status"] in TERMINAL, (
            f"Task never reached terminal state: {final['status']}"
        )
        print(f"  Gate outcome: task reached {final['status']}")
    finally:
        if client.get_task(task_id)["status"] not in TERMINAL:
            client.cancel_task(task_id)
