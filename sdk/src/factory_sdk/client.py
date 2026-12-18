"""HTTP client — submit a published `loop@version` as a task to POST /api/tasks."""

from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

from factory_sdk.auth import auth_headers
from factory_sdk.result import Err, Ok, Result
from factory_sdk.wire import error_detail, open_client

# A run pins an exact version, never "latest" — the same grammar every other
# `name@version` reference in the Loop DSL uses.
_LOOP_REF_PATTERN = re.compile(r"^(?P<name>[^@\s]+)@(?P<version>[^@\s]+)$")


@dataclass(frozen=True)
class LoopRef:
    name: str
    version: str

    def __str__(self) -> str:
        return f"{self.name}@{self.version}"


@dataclass(frozen=True)
class RunHandle:
    task_id: str
    run_id: str | None


@dataclass(frozen=True)
class SubmissionRejected:
    status_code: int
    detail: str

    def __str__(self) -> str:
        return f"submission rejected ({self.status_code}): {self.detail}"


def parse_loop_ref(text: str) -> Result[LoopRef, str]:
    match = _LOOP_REF_PATTERN.match(text)
    if match is None:
        return Err(f"loop reference {text!r} must look like 'name@version'")
    return Ok(LoopRef(match["name"], match["version"]))


def submit_loop_run(
    loop_ref: LoopRef,
    *,
    repo: str,
    description: str,
    project: str | None,
    params: dict[str, str],
    factory_url: str,
    transport: httpx.BaseTransport | None = None,
) -> Result[RunHandle, SubmissionRejected]:
    payload = _task_payload(loop_ref, repo, description, project, params)
    with open_client(
        base_url=factory_url.rstrip("/"), headers=auth_headers(), transport=transport
    ) as client:
        response = client.post("/api/tasks", json=payload)
    if not response.is_success:
        return Err(SubmissionRejected(response.status_code, error_detail(response)))
    return Ok(_handle_from(response.json()))


def _task_payload(
    loop_ref: LoopRef, repo: str, description: str, project: str | None, params: dict[str, str] | None
) -> dict:
    payload: dict = {
        "repo": repo,
        "description": description,
        "loopRef": str(loop_ref),
        "loopParams": dict(params or {}),
    }
    if project and project.strip():
        payload["project"] = project.strip()
    return payload


def _handle_from(body: dict) -> RunHandle:
    runs = body.get("runs") or []
    first = runs[0] if runs else None
    run_id = first.get("id") if isinstance(first, dict) else first
    return RunHandle(task_id=body.get("id", "unknown"), run_id=run_id)
