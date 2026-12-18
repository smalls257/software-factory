"""Read-only tools for the helper agent to look up live factory data."""

from __future__ import annotations

import json
import os

import httpx

from factory._orchestrator_auth import auth_headers

ORCHESTRATOR_URL = os.environ.get("ORCHESTRATOR_URL", "http://localhost:5085")


def _get(path: str) -> dict | list:
    with httpx.Client(timeout=30, headers=auth_headers()) as c:
        r = c.get(f"{ORCHESTRATOR_URL}{path}")
        _explain_refusal(r)
        r.raise_for_status()
        return r.json()


def _explain_refusal(response: httpx.Response) -> None:
    # The tool token lives 4 hours and is baked into this session's config; a long session needs to know why
    # every tool suddenly fails, and that only a new session carries a fresh token.
    reason = response.headers.get("X-Auth-Failure")
    if response.status_code == 401 and reason:
        raise RuntimeError(f"orchestrator refused this session: {reason}; restart the helper session to get a fresh token")


def _get_project_summary(project_id: str) -> str:
    project = _get(f"/api/projects/{project_id}")
    return json.dumps(project)


def _get_task_status(task_id: str) -> str:
    task = _get(f"/api/tasks/{task_id}")
    return json.dumps(task)


def _get_pipeline_overview(project_id: str) -> str:
    tasks = _get("/api/tasks")
    project_tasks = [t for t in tasks if t.get("projectId") == project_id]
    summary = [
        {"id": t["id"], "title": t["title"], "status": t["status"], "blueprint": t.get("blueprint")}
        for t in project_tasks
    ]
    return json.dumps(summary)


def _get_run_details(run_id: str) -> str:
    run = _get(f"/api/runs/{run_id}")
    return json.dumps(run)


def _get_gate_info(run_id: str) -> str:
    run = _get(f"/api/runs/{run_id}")
    gate_info = {
        "runId": run.get("id"),
        "status": run.get("status"),
        "nodeStates": run.get("nodeStates", {}),
    }
    return json.dumps(gate_info)


def _list_items_needing_decision(limit: int = 20) -> str:
    items = _get(f"/api/attention?resolved=false&limit={limit}")
    return json.dumps(items)


def register(mcp) -> None:
    @mcp.tool()
    def get_project_summary(project_id: str) -> str:
        """Get project details including name, phase, repos, and goals.

        Args:
            project_id: Project UUID
        """
        return _get_project_summary(project_id)

    @mcp.tool()
    def get_task_status(task_id: str) -> str:
        """Get a single task's status, run history, and error details.

        Args:
            task_id: Task UUID
        """
        return _get_task_status(task_id)

    @mcp.tool()
    def get_pipeline_overview(project_id: str) -> str:
        """List all tasks for a project with their current status and blueprint.

        Args:
            project_id: Project UUID
        """
        return _get_pipeline_overview(project_id)

    @mcp.tool()
    def get_run_details(run_id: str) -> str:
        """Get full details of a pipeline run including node states and artifacts.

        Args:
            run_id: Run UUID
        """
        return _get_run_details(run_id)

    @mcp.tool()
    def get_gate_info(run_id: str) -> str:
        """Get gate/approval status for a run — what checks ran and current state.

        Args:
            run_id: Run UUID
        """
        return _get_gate_info(run_id)

    @mcp.tool()
    def list_items_needing_decision(limit: int = 20) -> str:
        """List the unresolved items waiting on the user: gates to approve, agents asking for help, failures to acknowledge.

        Args:
            limit: Max items to return (default 20)
        """
        return _list_items_needing_decision(limit)
