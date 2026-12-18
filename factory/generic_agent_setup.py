"""Everything a registry agent node needs decided before its first attempt starts.

God Method guard: env, read-only paths, tool list, artifacts and output wiring used to be
assembled inside `run_generic_agent`. Each is a small named step here, so the runner only runs.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ConfigDict, create_model, model_validator

import factory.isolation as _isolation
import factory.observability as _observability
from factory.agent_report import render_system_prompt
from factory.cycle_provider_env import NonRetryableCycleError
from factory.engines.node_launch import prepare_launch
from factory.engines.types import AgentContract, EngineToolchain, OutputContract
from factory.locked_paths import readonly_paths
from factory.nodes._shared import ModelBinding, binding_record, require_model_config
from factory.provider_binding import node_base_env, pin_requeue_hint, pinned_provider_env
from factory.result import Err, Ok
from factory.secrets.node_env import resolved_node_layers
from factory.runtime_artifacts import (
    extract_mcp_server_configs, inject_mcp_env, inject_resolved_artifacts_into_prompt, is_observer_mode,
)

logger = logging.getLogger(__name__)

# Run-level control switches that ride in state.provider_env; they are not provider keys.
_RUN_CONTROL_KEYS = ("FACTORY_EXECUTION_MODE", "FACTORY_WORKSPACE_READONLY")


@dataclass(frozen=True)
class GenericAgentSetup:
    node_env: dict[str, str]
    role_cfg: dict
    isolation: object
    submit_tool: str | None
    extra_flags: list[str]
    output_path: Path | None
    max_retries: int
    schema: type
    submit_schema: dict
    system_prompt: str
    tools: list[str] | None
    unsupported_plugin_parts: tuple[str, ...] = ()
    toolchain: EngineToolchain | None = None
    # The contract the shared submit server enforces; None while a legacy extension registers its own.
    mcp_submit: OutputContract | None = None


def generic_role_cfg(config: dict) -> dict:
    """Translate node execution_environment into role_runner isolation config."""
    execution_environment = config.get("execution_environment") or {}
    return {
        "unix_user": execution_environment.get("unix_user"),
        "readonly": readonly_paths(execution_environment.get("readonly")),
    }


def generic_max_retries(config: dict) -> int:
    """Retry budget for a registry agent node."""
    execution_environment = config.get("execution_environment") or {}
    return int(execution_environment.get("max_retries", 0))


def schema_from_output_contract(output_contract: dict | None) -> type:
    """Build a schema validator from an output_contract; a declared field schema makes its required fields mandatory."""
    contract_declared = bool(output_contract)
    required_fields = _required_fields((output_contract or {}).get("schema"))

    @model_validator(mode="before")
    @classmethod
    def _reject_empty_when_contract_declared(cls, data: object) -> object:
        if contract_declared and not data:
            raise ValueError(
                "agent declared an output_contract (submit_tool/output_file) "
                "but returned an empty JSON object — no field satisfies it"
            )
        return data

    @model_validator(mode="after")
    def _reject_missing_nested_fields(self) -> object:
        missing = missing_required_fields((output_contract or {}).get("schema"), self.model_dump(), "")
        if missing:
            raise ValueError(f"the report lacks required fields declared by the agent's output schema: {missing}")
        return self

    return create_model(
        "GenericAgentOutput",
        # The report's fields are the agent's own; dropping them would lose its verdict.
        __config__=ConfigDict(extra="allow"),
        __validators__={
            "_reject_empty_when_contract_declared": _reject_empty_when_contract_declared,
            "_reject_missing_nested_fields": _reject_missing_nested_fields,
        },
        **{field: (Any, ...) for field in required_fields},
    )


def missing_required_fields(schema: object, value: object, path: str) -> list[str]:
    """Paths of required fields absent from `value`, looking inside nested objects and array items.

    Only the top level used to be checked, so a field required of every list item (a review comment's
    fix_by) could be left out without the platform noticing.
    """
    if not isinstance(schema, dict):
        return []
    if isinstance(value, list):
        item_schema = schema.get("items")
        return [m for i, item in enumerate(value) for m in missing_required_fields(item_schema, item, f"{path}[{i}]")]
    if not isinstance(value, dict):
        return []
    absent = [f"{path}.{name}".lstrip(".") for name in _required_fields(schema) if name not in value]
    properties = schema.get("properties") or {}
    nested = [missing_required_fields(properties.get(key), item, f"{path}.{key}".lstrip("."))
              for key, item in value.items()]
    return [*absent, *(m for found in nested for m in found)]


def _required_fields(field_schema: object) -> list[str]:
    required = field_schema.get("required") if isinstance(field_schema, dict) else None
    return [name for name in (required or []) if isinstance(name, str)]


def output_contract_with_schema(config: dict, contract: AgentContract) -> dict:
    """The node's output_contract with its real field schema filled in (from the legacy table or inline)."""
    declared = config.get("output_contract") or {}
    schema = contract.output.schema if contract.output else None
    return {**declared, "schema": schema} if schema is not None else declared


def resolve_generic_env(state: dict, config: dict, role: str) -> tuple[dict[str, str], dict]:
    """The node's env from its own pinned provider; the run-wide provider env is never read."""
    pinned, config_env, declared = resolved_node_layers(_pinned_env_or_raise(config, role), config, role)
    trace_env = _observability.agent_trace_env(session_id=state.get("session_id"))
    run_control = {k: v for k, v in state.get("provider_env", {}).items() if k in _RUN_CONTROL_KEYS}
    node_env = {**node_base_env(os.environ), **trace_env, **run_control, **pinned, **config_env, **declared}
    require_model_config(node_env, role)
    unresolved = ModelBinding({}, None, None, "unset", "unset")
    late_layers = [("pinned_provider", pinned), ("config_provider_env", config_env)]
    return node_env, binding_record(node_env, unresolved, late_layers)


def _pinned_env_or_raise(config: dict, role: str) -> dict[str, str]:
    match pinned_provider_env(config):
        case Ok(pinned):
            return pinned
        case Err(error):
            raise NonRetryableCycleError(f"{error}. {pin_requeue_hint(config)}")


def prepare_generic_agent(state: dict, config: dict, node_env: dict[str, str]) -> GenericAgentSetup:
    """Decide read-only paths, tools, isolation and output wiring. Raises the failures a loop can route."""
    role_cfg, node_env = _observer_adjusted(generic_role_cfg(config), node_env, config, state)
    isolation = _isolation.isolation_for_role(role_cfg, node_env)
    artifacts_config = config.get("resolved_artifacts")
    node_env = inject_mcp_env(node_env, config.get("mcp_servers") or extract_mcp_server_configs(artifacts_config))
    launch = prepare_launch(state, config, role_cfg, node_env)
    schema = schema_from_output_contract(output_contract_with_schema(config, launch.contract) or None)
    return GenericAgentSetup(
        node_env={**node_env, **launch.env}, role_cfg=role_cfg, isolation=isolation, submit_tool=launch.plan.submit_tool,
        extra_flags=[*launch.plan.args, *launch.artifacts.flags], output_path=launch.output_path,
        max_retries=generic_max_retries(config), schema=schema, submit_schema=_submit_schema(launch.contract, schema),
        system_prompt=_system_prompt(config, state, artifacts_config), tools=list(launch.contract.tools) or None,
        unsupported_plugin_parts=tuple(launch.artifacts.unsupported_plugin_parts),
        toolchain=launch.toolchain, mcp_submit=_mcp_submit(launch.contract, launch.plan.submit_tool),
    )


def _mcp_submit(contract: AgentContract, submit_tool: str | None) -> OutputContract | None:
    if contract.pi_extension or contract.output is None or not submit_tool:
        return None
    return contract.output


def _submit_schema(contract: AgentContract, fallback_model: type) -> dict:
    declared = contract.output.schema if contract.output else None
    return declared if isinstance(declared, dict) else fallback_model.model_json_schema()


def _observer_adjusted(role_cfg: dict, node_env: dict, config: dict, state: dict) -> tuple[dict, dict]:
    if not is_observer_mode(config.get("execution_mode") or node_env.get("FACTORY_EXECUTION_MODE"), state.get("closure")):
        return role_cfg, node_env
    whole_workspace = list(dict.fromkeys([*role_cfg["readonly"], "."]))
    observer_env = {**node_env, "FACTORY_EXECUTION_MODE": "observer", "FACTORY_WORKSPACE_READONLY": "1"}
    return {**role_cfg, "readonly": whole_workspace}, observer_env


def _system_prompt(config: dict, state: dict, resolved_artifacts) -> str:
    rendered = render_system_prompt(config.get("system_prompt") or "", state)
    return inject_resolved_artifacts_into_prompt(rendered, resolved_artifacts) or ""
