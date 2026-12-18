"""Starts a GitHub Actions workflow and records which run it started."""

from __future__ import annotations

import httpx

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.state import FactoryState


CATALOG_NODE = CatalogNode(
    name="start_github_workflow",
    description=(
        "Sends a workflow_dispatch event to GitHub Actions for a repo and workflow file. "
        "Use when a deploy or pipeline lives in a GitHub workflow. "
        "Do not use to wait for the run to finish (wait_for_github_workflow does that)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "repo": {"type": "string", "description": "owner/repo; the run's own repo when omitted"},
            "workflow": {"type": "string", "description": "workflow filename, e.g. deploy.yml"},
            "ref": {"type": "string", "default": "main", "description": "branch or tag to run on"},
            "inputs": {"type": "object", "description": "workflow_dispatch inputs"},
        },
        "required": ["workflow"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "workflow_run_id": {"type": "string"},
        },
    },
    declared_writes=["workflow_run_id"],
    timeout_seconds=120,
)

REQUIRED_SECRETS: list[SecretReq] = [
    SecretReq(
        name="GITHUB_TOKEN",
        scope_kind="project",
        description="repo:actions:write PAT or app token",
    ),
]

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Start GitHub workflow", tags=('deploy',),
    secrets=REQUIRED_SECRETS,
)


class StartGithubWorkflow(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        params = {"ref": "main", "repo": state.repo, **(ctx.get("params") or {})}
        error = _validate(ctx, params)
        if error:
            return _fail(state, ctx, error)
        token = ctx.get("secrets", {})["GITHUB_TOKEN"]
        url = _build_url(params)
        body = _build_body(params)
        headers = _build_headers(token)
        result = await _dispatch(url, body, headers)
        if isinstance(result, str):
            return _fail(state, ctx, result)
        if result.status_code >= 400:
            return _fail(state, ctx, f"GitHub API returned {result.status_code}: {result.text}")
        return _record_started_run(state, ctx, result)


def _validate(ctx: dict, params: dict) -> str | None:
    token = ctx.get("secrets", {}).get("GITHUB_TOKEN")
    if not token:
        return "missing required secret: GITHUB_TOKEN"
    for required in ("repo", "workflow", "ref"):
        if not params.get(required):
            return f"missing required param: {required}"
    return None


def _build_url(params: dict) -> str:
    repo = params["repo"]
    workflow = params["workflow"]
    return f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches"


def _build_body(params: dict) -> dict:
    # Without this GitHub answers with no body, and the run it started can only be guessed at.
    body: dict = {"ref": params["ref"], "return_run_details": True}
    if params.get("inputs"):
        body["inputs"] = params["inputs"]
    return body


def _build_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


async def _dispatch(url: str, body: dict, headers: dict) -> httpx.Response | str:
    # Temporal retries the activity on exception; routing transport failures
    # through state.error keeps retry semantics in the lifecycle graph rather
    # than ceding control to the workflow runtime.
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            return await client.post(url, json=body, headers=headers)
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


def _record_started_run(state: FactoryState, ctx: dict, resp: httpx.Response) -> FactoryState:
    run_id = resp.json().get("workflow_run_id") if resp.content else None
    if not run_id:
        # Waiting on "the latest run" instead can report an older deploy's success as this one's.
        return _fail(state, ctx, "GitHub accepted the workflow but did not say which run it started")
    ctx["workflow_run_id"] = str(run_id)
    state.lifecycle_context = ctx
    return state


def _fail(state: FactoryState, ctx: dict, error: str) -> FactoryState:
    state.lifecycle_context = ctx
    state.error = error
    return state


NODE_IMPL = StartGithubWorkflow()
