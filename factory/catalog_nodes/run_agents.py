"""Agent dispatch catalog node — invokes PI agents with full MCP capability."""

from __future__ import annotations

import os

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.failure_category import UNKNOWN
from factory.state import FactoryState

logger = logging.getLogger(__name__)

_DEFAULT_ORCHESTRATOR_URL = os.environ.get("FACTORY_API_URL", "http://localhost:5085")

CATALOG_NODE = CatalogNode(
    name="run_agents",
    description=(
        "Runs one or more agents with full tool access and records their results. "
        "Use when a loop step needs an agent to do open-ended work. "
        "Do not use for fixed commands, deploys or health checks."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "role": {"type": "string"},
            "project_id": {"type": "string"},
            "message": {"type": "string"},
            "agents": {"type": "array"},
            "provider": {"type": "string"},
            "model": {"type": "string"},
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "agent_output": {"type": "object"},
        },
    },
    declared_writes=["agent_output"],
    timeout_seconds=1800,
)

REQUIRED_SECRETS: list[SecretReq] = []

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Run agents", tags=("agents",), secrets=REQUIRED_SECRETS,
)


def invoke_agent(
    *,
    role: str,
    project_id: str,
    message: str = "",
    orchestrator_url: str = _DEFAULT_ORCHESTRATOR_URL,
    provider: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Build project context from the orchestrator, then invoke PI."""
    from factory.agents.agent_runner import (
        build_project_context,
        invoke_pi,
        parse_agent_output,
    )
    from factory.agents.orchestrator_client import OrchestratorClient

    client = OrchestratorClient(orchestrator_url)
    project = client.get_project(project_id)
    tasks = client.list_tasks()
    project_context = build_project_context(project, tasks)

    stdout = invoke_pi(
        role=role,
        project_context=project_context,
        conversation_history="",
        message=message,
        conversation_id=f"dispatch-{role}-{project_id}",
        orchestrator_url=orchestrator_url,
        provider=provider,
        model=model,
    )
    # Unlike agent_runner.main()'s Workbench Copilot turn, a lifecycle dispatch has
    # no human on the other end to notice a silently empty turn — raise instead
    # of manufacturing a success payload (tracker #76's headline incident).
    return parse_agent_output(stdout, raise_on_empty=True)


class RunAgents(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        params = ctx.get("params") or {}
        if agents_list := params.get("agents"):
            return _dispatch_group(state, ctx, params, agents_list)
        return _dispatch_single(state, ctx, params)


def _dispatch_single(state: FactoryState, ctx: dict, params: dict) -> FactoryState:
    role = params.get("role")
    project_id = params.get("project_id")
    if not role:
        return _fail(state, ctx, "missing required param: role")
    if not project_id:
        return _fail(state, ctx, "missing required param: project_id")

    orchestrator_url = ctx.get("orchestrator_url", _DEFAULT_ORCHESTRATOR_URL)
    from factory.agents.agent_runner import AgentProducedNoOutput
    try:
        result = invoke_agent(
            role=role,
            project_id=project_id,
            message=params.get("message", ""),
            orchestrator_url=orchestrator_url,
            provider=params.get("provider"),
            model=params.get("model"),
        )
    except AgentProducedNoOutput as exc:
        # Honest unknown, not a guess: this path tracks none of the fields
        # (turns/tokens/provider_errors) that would let it name infra vs.
        # agent-capability the way the pi.py backend can (tracker #76).
        return _fail(state, ctx, str(exc), category=UNKNOWN)
    except Exception as exc:
        return _fail(state, ctx, f"{type(exc).__name__}: {exc}")

    ctx["agent_output"] = result
    state.lifecycle_context = ctx
    return state


def _dispatch_group(state: FactoryState, ctx: dict, params: dict, agents: list[dict]) -> FactoryState:
    project_id = params.get("project_id")
    if not project_id:
        return _fail(state, ctx, "missing required param: project_id")

    orchestrator_url = ctx.get("orchestrator_url", _DEFAULT_ORCHESTRATOR_URL)
    results: list[dict] = []

    parallel = [a for a in agents if a.get("parallel", True)]
    sequential = [a for a in agents if not a.get("parallel", True)]
    if parallel:
        results.extend(_run_parallel(parallel, project_id, params, orchestrator_url))
    for a in sequential:
        results.append(_run_one(a["role"], project_id, params, orchestrator_url))

    ctx["agent_output"] = {"results": results}
    state.lifecycle_context = ctx
    return state


def _run_parallel(agents: list[dict], project_id: str, params: dict, orchestrator_url: str) -> list[dict]:
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=len(agents)) as pool:
        futures = {
            pool.submit(
                invoke_agent,
                role=a["role"],
                project_id=project_id,
                message=params.get("message", ""),
                orchestrator_url=orchestrator_url,
            ): a["role"] for a in agents
        }
        for future in as_completed(futures):
            role = futures[future]
            try:
                results.append({"role": role, **future.result()})
            except Exception as exc:
                logger.error("Agent dispatch failed", extra={"role": role, "error": str(exc)})
                results.append(_role_error(role, exc))
    return results


def _run_one(role: str, project_id: str, params: dict, orchestrator_url: str) -> dict:
    try:
        result = invoke_agent(
            role=role,
            project_id=project_id,
            message=params.get("message", ""),
            orchestrator_url=orchestrator_url,
        )
        return {"role": role, **result}
    except Exception as exc:
        return _role_error(role, exc)


def _role_error(role: str, exc: Exception) -> dict:
    from factory.agents.agent_runner import AgentProducedNoOutput
    entry: dict[str, Any] = {"role": role, "error": str(exc)}
    if isinstance(exc, AgentProducedNoOutput):
        # Same honest-unknown reasoning as _dispatch_single (tracker #76).
        entry["error_category"] = UNKNOWN
    return entry


def _fail(state: FactoryState, ctx: dict, error: str, category: str | None = None) -> FactoryState:
    state.lifecycle_context = ctx
    state.error = error
    state.error_category = category
    return state


NODE_IMPL = RunAgents()
