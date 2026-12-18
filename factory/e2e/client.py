"""Shared HTTP client for the e2e test suite."""

from __future__ import annotations

import hmac
import hashlib
import json
import time
from typing import Any

import requests


class FactoryClient:
    def __init__(self, orchestrator_url: str, context_url: str):
        self.base = orchestrator_url.rstrip("/")
        self.context = context_url.rstrip("/")
        self._s = requests.Session()
        self._s.headers["Content-Type"] = "application/json"

    # ── Raw request helpers ───────────────────────────────────────────────────

    def get(self, path: str, **kwargs) -> Any:
        r = self._s.get(f"{self.base}/api{path}", timeout=10, **kwargs)
        r.raise_for_status()
        return r.json() if r.content else None

    def post(self, path: str, body: dict | None = None, **kwargs) -> Any:
        r = self._s.post(f"{self.base}/api{path}", json=body, timeout=10, **kwargs)
        r.raise_for_status()
        return r.json() if r.content else None

    def patch(self, path: str, body: dict | None = None, **kwargs) -> Any:
        r = self._s.patch(f"{self.base}/api{path}", json=body, timeout=10, **kwargs)
        r.raise_for_status()
        return r.json() if r.content else None

    def delete(self, path: str, **kwargs) -> Any:
        r = self._s.delete(f"{self.base}/api{path}", timeout=10, **kwargs)
        r.raise_for_status()
        return r.json() if r.content else None

    def raw_post(self, path: str, **kwargs) -> requests.Response:
        """POST without raising, returns the Response for status inspection."""
        return self._s.post(f"{self.base}{path}", timeout=10, **kwargs)

    # ── Webhook helper ────────────────────────────────────────────────────────

    def post_webhook(
        self,
        event_type: str,
        payload: dict,
        secret: str | None = None,
        bad_signature: bool = False,
    ) -> requests.Response:
        body = json.dumps(payload)
        headers = {
            "X-GitHub-Event": event_type,
            "Content-Type": "application/json",
        }
        if secret:
            sig = "sha256=" + hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
            if bad_signature:
                sig = sig[:-4] + "xxxx"
            headers["X-Hub-Signature-256"] = sig
        return self._s.post(
            f"{self.base}/webhooks/github",
            data=body,
            headers=headers,
            timeout=15,
        )

    # ── Task helpers ──────────────────────────────────────────────────────────

    def create_task(
        self,
        description: str,
        repo: str,
        blueprint: str = "default",
        title: str | None = None,
        project_id: str | None = None,
        github_issue_number: int | None = None,
        created_by: str = "e2e_test",
    ) -> dict:
        body: dict = {
            "description": description,
            "repo": repo,
            "blueprint": blueprint,
            "createdBy": created_by,
        }
        if title:
            body["title"] = title
        if project_id:
            body["projectId"] = project_id
        if github_issue_number is not None:
            body["githubIssueNumber"] = github_issue_number
        return self.post("/tasks", body)

    def get_task(self, task_id: str) -> dict:
        return self.get(f"/tasks/{task_id}")

    def list_tasks(self, **params) -> list[dict]:
        qs = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
        return self.get(f"/tasks{'?' + qs if qs else ''}")

    def list_runs(self, task_id: str | None = None) -> list[dict]:
        qs = f"?taskId={task_id}" if task_id else ""
        return self.get(f"/runs{qs}")

    def cancel_task(self, task_id: str) -> None:
        try:
            self.delete(f"/tasks/{task_id}")
        except Exception:
            pass  # already terminal — that's fine

    # ── Project helpers ───────────────────────────────────────────────────────

    def create_project(self, name: str, description: str = "") -> dict:
        return self.post("/projects", {"name": name, "description": description})

    def delete_project(self, project_id: str) -> None:
        try:
            self.delete(f"/projects/{project_id}")
        except Exception:
            pass

    def add_repo(self, project_id: str, repo: str) -> None:
        self.post(f"/projects/{project_id}/repos", {"repo": repo})

    # ── Polling ───────────────────────────────────────────────────────────────

    def poll_until(
        self,
        fn,
        timeout: int = 60,
        interval: float = 2.0,
        desc: str = "condition",
    ) -> Any:
        deadline = time.time() + timeout
        while time.time() < deadline:
            result = fn()
            if result:
                return result
            time.sleep(interval)
        raise TimeoutError(f"Timed out after {timeout}s waiting for: {desc}")

    def wait_for_task_status(
        self,
        task_id: str,
        expected: str | set[str],
        timeout: int = 60,
    ) -> dict:
        states = {expected} if isinstance(expected, str) else expected
        return self.poll_until(
            lambda: task if (task := self.get_task(task_id))["status"] in states else None,
            timeout=timeout,
            desc=f"task {task_id} status in {states}",
        )
