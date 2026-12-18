"""Asks a person for help via an orchestrator attention item. The run always ends failed."""

from __future__ import annotations

import os
from typing import Any

import httpx

from factory.action_descriptor import describe_catalog_action
from factory._orchestrator_auth import auth_headers
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.failure_category import INFRA
from factory.state import FactoryState

CATALOG_NODE = CatalogNode(
    name="ask_for_help",
    description=(
        "Creates a human-visible attention item in the orchestrator and leaves the run failed "
        "so it is never reported as completed. "
        "Use when a loop cannot continue without a person (a check could not run, work needs a decision). "
        "Do not use to report a normal success or to open a tracked issue (open_issue does that)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "message": {"type": "string"},
            "severity": {"type": "string", "enum": ["info", "warning", "critical"], "default": "warning"},
            "event_type": {"type": "string", "default": "attention_raised"},
            "node": {"type": "string"},
            "metadata": {"type": "object"},
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "attention_id": {"type": "string"},
            "attention_raised": {"type": "boolean"},
        },
    },
    declared_writes=["attention_id", "attention_raised", "error"],
    timeout_seconds=30,
)

REQUIRED_SECRETS: list[SecretReq] = []

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Ask for help", reads=("error",), tags=("people",),
    secrets=REQUIRED_SECRETS,
)


def _base_url(ctx: dict[str, Any]) -> str:
    raw = ctx.get("orchestrator_url") or os.environ.get("ORCHESTRATOR_URL") or os.environ.get("FACTORY_API_URL", "http://localhost:5085")
    return str(raw).rstrip("/")


def _resolve_message(params: dict[str, Any], state: FactoryState, ctx: dict[str, Any]) -> str:
    return str(params.get("message") or params.get("title") or state.error or ctx.get("error") or "").strip()


def _task_id(state: FactoryState, ctx: dict[str, Any]) -> str | None:
    return state.task_id or ctx.get("task_id")


def _build_payload(params: dict[str, Any], state: FactoryState, ctx: dict[str, Any], message: str) -> dict[str, Any]:
    metadata = dict(params.get("metadata") or {})
    metadata.setdefault("severity", str(params.get("severity") or "warning"))
    if params.get("title"):
        metadata.setdefault("title", str(params["title"]))
    if upstream_error := (state.error or ctx.get("error")):
        metadata.setdefault("upstream_error", str(upstream_error))
    return {
        "run_id": str(ctx["run_id"]),
        "task_id": str(_task_id(state, ctx)),
        "node": str(params.get("node") or ctx.get("node_id") or "ask_for_help"),
        "event_type": str(params.get("event_type") or "attention_raised"),
        "message": message,
        "metadata": metadata,
    }


def _fail(state: FactoryState, ctx: dict[str, Any], error: str, category: str | None = None) -> FactoryState:
    ctx["attention_raised"] = False
    state.lifecycle_context = ctx
    state.error = error
    if category is not None:
        state.error_category = category
    return state


class AskForHelp(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        params = ctx.get("params") or {}
        message = _resolve_message(params, state, ctx)
        if not ctx.get("run_id"):
            return _fail(state, ctx, "ask_for_help needs the executing run id in lifecycle_context['run_id']")
        if not _task_id(state, ctx):
            return _fail(state, ctx, "ask_for_help needs a task id on the state or in lifecycle_context['task_id']")
        if not message:
            return _fail(state, ctx, "missing required param: message")
        url = f"{_base_url(ctx)}/api/attention"
        payload = _build_payload(params, state, ctx, message)
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(url, json=payload, headers=auth_headers())
        except Exception as exc:
            return _fail(state, ctx, f"{type(exc).__name__}: {exc}", category=INFRA)
        if resp.status_code >= 400:
            return _fail(state, ctx, f"orchestrator returned {resp.status_code}: {resp.text}")
        data = resp.json() if resp.content else {}
        ctx["attention_id"] = str(data.get("id", ""))
        ctx["attention_raised"] = True
        state.lifecycle_context = ctx
        # A run that asked a person for help has not completed; keep any earlier error as the cause.
        if not state.error:
            state.error = f"asked for help: {message}"
        return state


NODE_IMPL = AskForHelp()
