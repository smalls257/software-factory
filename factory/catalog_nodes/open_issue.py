"""Files a GitHub issue describing the lifecycle failure. Terminal node.

Delegates the actual GitHub call to the orchestrator's POST /api/github/{owner}/{name}/issues
endpoint, which mints an App installation token. The factory App identity stays
inside the orchestrator; worker processes never hold a PAT for this op.
"""

from __future__ import annotations

import httpx

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.catalog_nodes._github_client import open_issue
from factory.state import FactoryState


CATALOG_NODE = CatalogNode(
    name="open_issue",
    description=(
        "Creates a GitHub issue that captures a lifecycle failure; succeeds once the issue is filed. "
        "Use when a failure needs a tracked, assignable record. "
        "Do not use to alert a person right now (ask_for_help does that) or to change code."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "repo": {"type": "string", "description": "owner/repo"},
            "title": {"type": "string", "description": "Issue title"},
            "labels": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Labels to apply (optional — defaults to [lifecycle-failure])",
            },
        },
        "required": ["repo", "title"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "issue_url": {"type": "string", "description": "HTML URL of the created issue"},
        },
    },
    declared_writes=["issue_url"],
    timeout_seconds=60,
)

# The orchestrator mints the GitHub App token; the worker holds no secret for this action.
REQUIRED_SECRETS: list[SecretReq] = []

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Open issue", reads=("error",), tags=('people',),
    secrets=REQUIRED_SECRETS,
)


class OpenIssue(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        if err := _validate(ctx):
            return _fail(state, ctx, err)
        params = ctx.get("params", {})
        body_text = _build_body_text(ctx)
        labels = params.get("labels") or ["lifecycle-failure"]
        # Temporal retries the activity on exception; routing transport/HTTP failures
        # through state.error keeps retry semantics in the lifecycle graph rather
        # than ceding control to the workflow runtime.
        try:
            issue = await open_issue(
                repo=params["repo"],
                title=params["title"],
                body=body_text,
                labels=labels,
                ctx=ctx,
            )
        except httpx.HTTPStatusError as exc:
            return _fail(state, ctx, f"orchestrator returned {exc.response.status_code}: {exc.response.text}")
        except Exception as exc:
            return _fail(state, ctx, f"{type(exc).__name__}: {exc}")
        return _record_success(state, ctx, issue.url)


def _validate(ctx: dict) -> str | None:
    params = ctx.get("params", {})
    for required in ("repo", "title"):
        if not params.get(required):
            return f"missing required param: {required}"
    return None


def _build_body_text(ctx: dict) -> str:
    params = ctx.get("params", {})
    upstream_error = ctx.get("error", "unknown")
    repo = params.get("repo", "unknown")
    branch = ctx.get("branch", "unknown")
    commit = ctx.get("commit_sha", "unknown")
    env = ctx.get("env", "unknown")
    return (
        f"**Repo:** {repo}\n"
        f"**Branch:** {branch}\n"
        f"**Commit:** {commit}\n"
        f"**Env:** {env}\n\n"
        f"**Error:**\n```\n{upstream_error}\n```\n"
    )


def _record_success(state: FactoryState, ctx: dict, issue_url: str) -> FactoryState:
    # Filing the bug IS the node's success contract; the upstream lifecycle error
    # is captured in the issue body and is no longer a runtime concern.
    ctx["issue_url"] = issue_url
    state.lifecycle_context = ctx
    state.error = None
    return state


def _fail(state: FactoryState, ctx: dict, error: str) -> FactoryState:
    state.lifecycle_context = ctx
    state.error = error
    return state


NODE_IMPL = OpenIssue()
