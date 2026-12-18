"""Polls a GitHub Actions workflow run until completion or timeout."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.failure_category import INFRA
from factory.state import FactoryState

CATALOG_NODE = CatalogNode(
    name="wait_for_github_workflow",
    description=(
        "Polls a GitHub Actions workflow run until it completes and records its status and conclusion. "
        "Use when a loop must know whether a started workflow succeeded. "
        "Do not use to start a workflow (start_github_workflow does that)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "repo": {"type": "string", "description": "owner/repo; the run's own repo when omitted"},
            "workflow": {"type": "string", "description": "workflow filename or id"},
            "run_id": {"type": ["string", "integer"], "description": "numeric workflow run id"},
            "branch": {"type": "string"},
            "head_sha": {"type": "string"},
            "poll_interval_seconds": {"type": "number", "default": 10},
            "timeout_seconds": {"type": "number", "default": 300},
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "workflow_run_id": {"type": "string"},
            "workflow_status": {"type": "string"},
            "workflow_conclusion": {"type": "string"},
            "workflow_url": {"type": "string"},
        },
    },
    declared_writes=["workflow_run_id", "workflow_status", "workflow_conclusion", "workflow_url"],
    timeout_seconds=600,
)

REQUIRED_SECRETS: list[SecretReq] = [
    SecretReq(name="GITHUB_TOKEN", scope_kind="project", description="GitHub token with actions:read scope"),
]

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Wait for GitHub workflow", tags=('deploy',),
    secrets=REQUIRED_SECRETS,
)


def _resolve_run_id(params: dict[str, Any], ctx: dict[str, Any]) -> str | None:
    raw = params.get("run_id") or ctx.get("workflow_run_id")
    text = str(raw).strip() if raw is not None else ""
    return text if text.isdigit() else None


def _validate(ctx: dict[str, Any]) -> str | None:
    if not (ctx.get("secrets") or {}).get("GITHUB_TOKEN"):
        return "missing required secret: GITHUB_TOKEN"
    params = ctx.get("params") or {}
    if not params.get("repo"):
        return "missing required param: repo"
    if not _resolve_run_id(params, ctx) and not params.get("workflow"):
        return "missing required param: workflow or run_id"
    return None


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _request_spec(params: dict[str, Any], run_id: str | None) -> tuple[str, dict[str, Any]]:
    repo = params["repo"]
    if run_id is not None:
        return f"https://api.github.com/repos/{repo}/actions/runs/{run_id}", {}
    query: dict[str, Any] = {"per_page": 1}
    for key in ("branch", "head_sha"):
        if params.get(key):
            query[key] = params[key]
    return f"https://api.github.com/repos/{repo}/actions/workflows/{params['workflow']}/runs", query


def _extract_run(payload: dict[str, Any], run_id: str | None) -> dict[str, Any] | None:
    if run_id is not None:
        return payload
    runs = payload.get("workflow_runs") or []
    return runs[0] if runs else None


def _write_run_fields(ctx: dict[str, Any], run: dict[str, Any]) -> None:
    ctx["workflow_run_id"] = str(run.get("id", ""))
    ctx["workflow_status"] = str(run.get("status") or "")
    ctx["workflow_conclusion"] = str(run.get("conclusion") or "")
    ctx["workflow_url"] = str(run.get("html_url") or "")


def _fail(state: FactoryState, ctx: dict[str, Any], error: str, category: str | None = None) -> FactoryState:
    state.lifecycle_context = ctx
    state.error = error
    if category is not None:
        state.error_category = category
    return state


async def _fetch_once(
    client: httpx.AsyncClient, url: str, query: dict[str, Any], headers: dict[str, str],
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    try:
        resp = await client.get(url, params=query, headers=headers)
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}", INFRA
    if resp.status_code >= 400:
        return None, f"GitHub API returned {resp.status_code}: {resp.text}", None
    return resp.json(), None, None


class WaitForGithubWorkflow(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        ctx["params"] = params = {"repo": state.repo, **(ctx.get("params") or {})}
        if err := _validate(ctx):
            return _fail(state, ctx, err)
        run_id = _resolve_run_id(params, ctx)
        label = run_id or str(params.get("workflow"))
        timeout_s = min(float(params.get("timeout_seconds", 300)), float(CATALOG_NODE.timeout_seconds))
        interval_s = max(0.0, float(params.get("poll_interval_seconds", 10)))
        url, query = _request_spec(params, run_id)
        hdrs = _headers((ctx.get("secrets") or {})["GITHUB_TOKEN"])
        deadline = time.monotonic() + timeout_s
        last_run: dict[str, Any] | None = None
        async with httpx.AsyncClient(timeout=15) as client:
            while True:
                payload, err, cat = await _fetch_once(client, url, query, hdrs)
                if err is not None:
                    return _fail(state, ctx, err, category=cat)
                last_run = _extract_run(payload or {}, run_id)
                if last_run and last_run.get("status") == "completed":
                    _write_run_fields(ctx, last_run)
                    state.lifecycle_context = ctx
                    if ctx["workflow_conclusion"] != "success":
                        state.error = f"workflow {label} concluded with {ctx['workflow_conclusion'] or 'unknown'}"
                    return state
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(interval_s, remaining))
        if last_run:
            _write_run_fields(ctx, last_run)
        return _fail(state, ctx, f"timed out after {timeout_s:g}s waiting for workflow {label}")


NODE_IMPL = WaitForGithubWorkflow()
