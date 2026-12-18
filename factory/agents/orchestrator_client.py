"""Lightweight HTTP client for the orchestrator REST API."""

from __future__ import annotations

import httpx

from factory._orchestrator_auth import auth_headers


class OrchestratorClient:
    """Thin wrapper around the orchestrator API for use by agent_runner."""

    def __init__(self, base_url: str, timeout: float = 30.0):
        self._base = base_url.rstrip("/")
        self._timeout = timeout

    def get_project(self, project_id: str) -> dict:
        return self._get(f"/api/projects/{project_id}")

    def list_tasks(self) -> list[dict]:
        return self._get("/api/tasks")

    def get_conversation(self, project_id: str, role: str) -> dict | None:
        try:
            return self._get(f"/api/projects/{project_id}/conversations?role={role}")
        except httpx.HTTPStatusError:
            return None

    def _get(self, path: str):
        with httpx.Client(timeout=self._timeout, headers=auth_headers()) as client:
            resp = client.get(f"{self._base}{path}")
            resp.raise_for_status()
            return resp.json()
