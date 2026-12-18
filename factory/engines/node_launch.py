"""Decide how one registry agent node launches: its contract, the engine's plan and its artifact files.

Violation prevented: Distributed Monolith. `generic_agent_setup.py` used to branch on the engine
five times to build flags, so a new engine edited the setup. This module asks `launch_plan` and
passes the engine name through; the only engine-shaped input is the toolchain the sandbox declared.
A run with no declared toolchain, or a contract the engine refuses, stops loudly (Silent Fallback).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, replace
from pathlib import Path

from factory.agent_workspace import CONTAINER_WORKSPACE
from factory.agents.tool_policy import UnknownToolError
from factory.artifact_materializer import MaterializedArtifacts, materialize_artifacts, restrict_tools
from factory.cycle_provider_env import NonRetryableCycleError
from factory.engines import launch_plan, neutral_agent_contract
from factory.engines.selection import engine_of_env
from factory.engines.types import OUTPUT_FILE_ENV, AgentContract, EngineName, EngineToolchain, LaunchPlan
from factory.result import Err, Ok

logger = logging.getLogger(__name__)


class LaunchRefusedError(UnknownToolError):
    """The engine cannot honor this agent's contract; routed as a node failure the loop can handle."""


@dataclass(frozen=True)
class NodeLaunch:
    contract: AgentContract
    plan: LaunchPlan
    artifacts: MaterializedArtifacts
    output_path: Path | None
    env: dict[str, str]
    toolchain: EngineToolchain


def prepare_launch(state: dict, config: dict, role_cfg: dict, node_env: dict) -> NodeLaunch:
    """The contract the node runs under, the engine's plan for it, and the files its artifacts need."""
    engine = engine_of_env(node_env)
    toolchain = run_toolchain(state, engine)
    contract = replace(_effective_contract(config, role_cfg), uses_run_mcp_servers=_carries_mcp_servers(node_env))
    plan = _plan_or_refuse(contract, engine, _toolchain_for_launch(toolchain, node_env, contract.output is not None))
    artifacts = _materialized(config.get("resolved_artifacts"), engine, state.get("container_id"), toolchain)
    output_path, env = _anchored_env(plan, state.get("workspace", ""), state.get("container_id"))
    return NodeLaunch(contract, plan, artifacts, output_path, env, toolchain)


def run_toolchain(state: dict, engine: EngineName) -> EngineToolchain:
    """This run's sandbox toolchain for `engine`; a run that recorded none is a setup bug, never a default."""
    declared = state.get("engine_toolchains") or {}
    if engine not in declared:
        raise NonRetryableCycleError(
            f"this run's sandbox declares no {engine!r} toolchain (it declares {sorted(declared)}); "
            "pipeline setup must record the toolchains before an agent node runs")
    entry = declared[engine]
    return entry if isinstance(entry, EngineToolchain) else EngineToolchain(**entry)


def _effective_contract(config: dict, role_cfg: dict) -> AgentContract:
    """The agent's contract narrowed by its attached skills and by this run's read-only paths."""
    match neutral_agent_contract(config):
        case Err(error):
            raise LaunchRefusedError(error)
        case Ok(contract):
            skills_docs = (config.get("resolved_artifacts") or {}).get("skills_docs")
            tools = restrict_tools(list(contract.tools) or None, skills_docs)
            return replace(contract, tools=tuple(tools or ()), readonly=tuple(role_cfg["readonly"]))


def _carries_mcp_servers(node_env: dict) -> bool:
    return "FACTORY_MCP_SERVERS_JSON" in node_env


def _toolchain_for_launch(toolchain: EngineToolchain, node_env: dict, contract_has_output: bool) -> EngineToolchain:
    # The MCP adapter is launched only for a run that carries MCP servers; otherwise it is not offered.
    # The submit server is one of them, so a contract with an output keeps the adapter too.
    keeps_adapter = _carries_mcp_servers(node_env) or contract_has_output
    return toolchain if keeps_adapter else replace(toolchain, mcp_adapter=None)


def _plan_or_refuse(contract: AgentContract, engine: EngineName, toolchain: EngineToolchain) -> LaunchPlan:
    match launch_plan(contract, engine, toolchain):
        case Err(error):
            raise LaunchRefusedError(f"agent {contract.name!r} cannot launch on engine {engine!r}: {error}")
        case Ok(plan):
            return plan


def _anchored_env(plan: LaunchPlan, workspace: str, container_id: str | None) -> tuple[Path | None, dict[str, str]]:
    """The plan's env with its workspace-relative submit file placed where the engine will write it."""
    env = dict(plan.env)
    relative = env.get(OUTPUT_FILE_ENV)
    if not relative:
        return None, env
    base = CONTAINER_WORKSPACE if container_id else workspace
    env[OUTPUT_FILE_ENV] = os.path.join(base, relative)
    return Path(base) / relative, env


def _materialized(resolved_artifacts: dict | None, engine: EngineName, container_id: str | None, toolchain: EngineToolchain):
    result = materialize_artifacts(resolved_artifacts, engine=engine, container_id=container_id, toolchain=toolchain)
    if result.unsupported_plugin_parts:
        logger.warning("%s cannot load these plugin parts: %s", engine, ", ".join(result.unsupported_plugin_parts))
    return result
