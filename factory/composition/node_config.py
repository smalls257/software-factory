"""Closure node -> the node_config dict execute_node already consumes.

WHY THIS IS ONE FUNCTION PER KIND: the closure leaf is the only description of
the node the worker reads mid-run, so everything the executor needs (prompt,
model binding, tools, script source) must be copied here. A field left out of
this mapping reaches the executor as "not declared" with no error, so the
golden at scripts/gates/wire/agent_node_config.golden.json pins the agent shape
and tests/composition/test_node_config_from_closure.py binds this file to it.
"""
from factory.engines.selection import pinned_engine_stamp
from factory.composition.closure_graph import KIND_AGENT, resolve_kind
from factory.runtime_artifacts import extract_mcp_server_configs, inject_resolved_artifacts_into_prompt


def node_config_from_closure(node: dict) -> dict:
    """The resolved node config for one closure node."""
    return (
        _agent_node_config(node)
        if resolve_kind(node) == KIND_AGENT
        else _action_node_config(node)
    )


def _agent_node_config(node: dict) -> dict:
    config = node.get("config") or {}
    prompt = config.get("prompt") or {}
    model_binding = config.get("model_binding") or {}
    resolved_artifacts = config.get("resolved_artifacts")
    node_cfg = {
        "node_name": node["name"],
        "node_type": "agent",
        # `agents` rows carry no function_ref (migration 042 retires the concept).
        # Null is what routes execute_node to the generic agent path.
        "function_ref": None,
        "system_prompt": inject_resolved_artifacts_into_prompt(prompt.get("system"), resolved_artifacts),
        "task_prompt_template": prompt.get("task_template"),
        "model": model_binding.get("model"),
        "provider_id": model_binding.get("provider_id"),
        "provider_env": {},
        "resolved_provider": config.get("resolved_provider"),
        # Stamped at pin cut; the worker picks the node's engine from this and nothing else.
        "resolved_engine": pinned_engine_stamp(config),
        "tools": [],
        "output_schema": None,
        "reads": [],
        "writes": [],
        "required_secrets": [],
        "gate_policy": None,
        "output_contract": config.get("output_contract"),
        "execution_environment": config.get("execution_environment"),
        "skills": config.get("skills"),
        "params": config.get("params"),
    }
    if resolved_artifacts is not None:
        node_cfg["resolved_artifacts"] = resolved_artifacts
        mcp_servers = extract_mcp_server_configs(resolved_artifacts)
        if mcp_servers:
            node_cfg["mcp_servers"] = mcp_servers
    return node_cfg


def _action_node_config(node: dict) -> dict:
    """Non-agent nodes (action, loop, and the legacy `gate` spelling read as
    action), built from the closure node's config. `runtime` and `source_code`
    describe a script node that the worker runs in the sandbox (factory/script_node.py)."""
    config = node.get("config") or {}
    defaults = config.get("defaults") or {}
    return {
        "node_name": node["name"],
        "node_type": node.get("kind", "action"),
        "function_ref": config.get("function_ref"),
        "runtime": config.get("runtime"),
        "source_code": config.get("source_code"),
        "system_prompt": defaults.get("system_prompt"),
        "task_prompt_template": defaults.get("task_prompt_template"),
        "model": defaults.get("model"),
        "provider_id": defaults.get("provider_id"),
        "provider_env": {},
        "tools": _tool_configs(config.get("tools")),
        "output_schema": None,
        "reads": config.get("reads") or [],
        "writes": config.get("writes") or [],
        "required_secrets": config.get("required_secrets") or [],
        "gate_policy": config.get("gate_policy"),
        # This registry row has no column for these three (migration 042 put
        # them on `agents` only). Explicit None is "not declared", which is a
        # different fact from an absent key.
        "output_contract": None,
        "execution_environment": None,
        "skills": None,
        "params": config.get("params"),
    }


def _tool_configs(raw_tools) -> list:
    """A stored tool entry is
    sparse by authoring convenience, not by contract, so each entry's missing
    fields get defaults here rather than at every consumer."""
    if not isinstance(raw_tools, list):
        return []
    return [_tool_config(entry) for entry in raw_tools]


def _tool_config(entry: dict) -> dict:
    entry = entry if isinstance(entry, dict) else {}
    permissions = entry.get("permissions")
    return {
        "name": entry.get("name") or "",
        "tool_type": entry.get("tool_type") or "mcp",
        "description": entry.get("description") or "",
        "permissions": permissions if isinstance(permissions, dict) else {},
        "schema": None,
    }


def with_cycle_number(config: dict, cycle_number: int | None) -> dict:
    """Tag a node's config with the run cycle it executes in so its log chunks can say where they came from."""
    return {**config, "cycle_number": cycle_number}
