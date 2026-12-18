"""Service connectivity and health checks.

These tests verify the stack is reachable before running more complex tests.
All are fast and don't modify any state.
"""

from __future__ import annotations

import pytest
import requests


def test_orchestrator_responds(client):
    """Orchestrator API is up and returns a valid response."""
    result = client.get("/projects?limit=1")
    assert isinstance(result, list), f"Expected list, got {type(result)}"


def test_orchestrator_blueprints_endpoint_responds(client):
    """
    /api/blueprints endpoint returns a list (may be empty if the Python worker
    hasn't registered blueprints yet — that's a runtime concern, not a startup one).
    """
    blueprints = client.get("/blueprints")
    assert isinstance(blueprints, list), f"Expected list, got {type(blueprints)}"
    if blueprints:
        names = [b["name"] for b in blueprints]
        print(f"\n  Available blueprints: {', '.join(names)}")
    else:
        print("\n  No blueprints registered yet (worker may not have connected)")


def test_context_service_responds(context_url):
    """Context service health endpoint is reachable."""
    r = requests.get(f"{context_url}/health", timeout=5)
    assert r.status_code == 200, f"Context service /health returned {r.status_code}"


def test_context_service_has_providers(context_url):
    """At least one provider is configured in the context service."""
    r = requests.get(f"{context_url}/providers", timeout=5)
    assert r.status_code == 200
    providers = r.json()
    assert len(providers) > 0, (
        "No providers configured in context-service. "
        "Add a provider via /providers before running the pipeline."
    )
    for p in providers:
        status = "active" if p.get("is_active") else "inactive"
        default = " (default)" if p.get("is_default") else ""
        print(f"\n  Provider: {p['display_name']} — {status}{default}")


def test_redis_indirectly_via_task_list(client):
    """
    Tasks list endpoint uses Redis for event bus — if Redis is down, this
    request may hang or return an error rather than a list.
    """
    # Just confirm we get a list back promptly
    result = client.list_tasks(limit=5)
    assert isinstance(result, list)


@pytest.mark.live_only
def test_llama_proxy_responds(llama_url):
    """Llama proxy /v1/models endpoint is reachable."""
    r = requests.get(f"{llama_url}/v1/models", timeout=10)
    assert r.status_code == 200, f"Llama proxy returned {r.status_code}: {r.text[:200]}"
    data = r.json()
    assert "data" in data or "models" in data or "object" in data, (
        f"Unexpected /v1/models response shape: {list(data.keys())}"
    )


@pytest.mark.live_only
def test_temporal_worker_picks_up_tasks(client):
    """
    Create a task and verify the Temporal worker picks it up (run created within 20s).
    Cleans up regardless of outcome.
    """
    import uuid
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=f"[E2E temporal health probe {run_id}]",
        repo="example-org/e2e-health-probe",
        blueprint="default",
        title=f"[E2E temporal probe {run_id}]",
    )
    try:
        client.poll_until(
            lambda: len(client.list_runs(task_id=task["id"])) > 0,
            timeout=20,
            interval=2,
            desc=f"run created for task {task['id']}",
        )
    finally:
        client.cancel_task(task["id"])
