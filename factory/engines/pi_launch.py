"""The `pi` engine's launch plan, built from the neutral contract and the sandbox's toolchain.

Violation prevented: Distributed Monolith. The extension flag, the tool allow-list and the MCP
adapter path used to be assembled in `generic_agent_setup.py` from a half-neutral config dict and
a literal image path, so adding an engine meant editing the setup. Here the knowledge of what
`pi` takes lives in one module, the adapter path comes from the toolchain (never a literal), and a
tool `pi` cannot express is an `Err`, not a dropped restriction (Silent Fallback).
"""

from __future__ import annotations

from pathlib import Path

from factory.agents.tool_policy import UnknownToolError, engine_tool_flags, permitted_tools
from factory.engines import interfaces
from factory.engines import platform_servers
from factory.engines.types import OUTPUT_FILE_ENV, AgentContract, EngineToolchain, LaunchPlan
from factory.result import Err, Ok, Result

# `--tools` is an allow-list for extension tools too, so the adapter's gateway tool must be on it.
# Recorded from the adapter's index.ts (v2.4.0).
MCP_GATEWAY_TOOL = "mcp"


# Relative to the repo root, which is where every image bakes the factory package; pi's own bash has no
# bounds, so an agent holding the `bash` capability loads this extension to replace it with the bounded one.
ENGINE_TOOLS_EXTENSION = "factory/extensions/src/engine_tools.ts"
_REPO_ROOT = Path(__file__).resolve().parents[2]


def plan(contract: AgentContract, toolchain: EngineToolchain) -> Result[LaunchPlan]:
    """What `pi` is launched with for this contract; an Err names the tool or part it cannot honor."""
    if _submits_through_server(contract) and not toolchain.mcp_adapter:
        # Without the adapter the submit server is never loaded, and the agent loops until its budget ends.
        return Err(f"the {toolchain.version!r} pi toolchain declares no MCP adapter, so {contract.output.submit_tool!r} cannot be offered")
    try:
        capabilities = permitted_tools(contract.tools, readonly=_whole_workspace_readonly(contract))
        flags = [*_extension_flags(contract, toolchain.mcp_adapter, capabilities), *_tool_flags(contract, toolchain.mcp_adapter)]
    except UnknownToolError as exc:
        return Err(str(exc))
    return Ok(LaunchPlan(
        engine="pi", capabilities=capabilities, submit_tool=_submit_tool(contract), args=tuple(flags), env=_env(contract),
    ))


def _whole_workspace_readonly(contract: AgentContract) -> bool:
    return "." in contract.readonly


def _extension_flags(contract: AgentContract, adapter: str | None, capabilities: tuple[str, ...]) -> list[str]:
    # Discovery is off and every extension is named: an installed adapter is not discovered on its
    # own, and a live run without it offered no submit tool at all.
    own = contract.pi_extension or (ENGINE_TOOLS_EXTENSION if "bash" in capabilities else None)
    named = [str(_REPO_ROOT / own)] if own else []
    return ["--no-extensions", *(arg for path in [*named, *([adapter] if adapter else [])] for arg in ("-e", path))]


def _tool_flags(contract: AgentContract, adapter: str | None) -> list[str]:
    flags = engine_tool_flags(list(contract.tools), readonly=_whole_workspace_readonly(contract), engine="pi")
    if "--tools" not in flags:
        return flags
    at = flags.index("--tools") + 1
    return [*flags[:at], ",".join([flags[at], *_registered_tools(contract, adapter)]), *flags[at + 1:]]


def _registered_tools(contract: AgentContract, adapter: str | None) -> list[str]:
    # `--tools` gates tools that extensions and the adapter register, not only built-ins: a submit
    # tool missing from it cannot be called, and the agent loops until its turn budget runs out.
    # The adapter's gateway reaches every configured server, so it is offered only to a run whose
    # artifacts attach servers; otherwise it is a tool the agent was never given (Tier 2 caught it).
    gateway = [MCP_GATEWAY_TOOL] if adapter and contract.uses_run_mcp_servers else []
    granted = [*gateway, *platform_servers.tool_names(contract.platform_servers)]
    if not (contract.output and contract.output.submit_tool):
        return granted
    return [*granted, contract.output.submit_tool]


def _submits_through_server(contract: AgentContract) -> bool:
    # A legacy extension registers its own submit tool; every other contract uses the shared server (D5).
    return contract.output is not None and not contract.pi_extension


def _submit_tool(contract: AgentContract) -> str | None:
    return contract.output.submit_tool if contract.output else None


def _env(contract: AgentContract) -> dict[str, str]:
    env = dict(interfaces.bash_bounds_env())
    # Whoever writes the report (a legacy extension or the shared submit server), the runner finds it
    # through this: without it a pi run's submitted report was ignored and its prose parsed instead.
    if contract.output and contract.output.output_file:
        env[OUTPUT_FILE_ENV] = contract.output.output_file
    if contract.platform_servers:
        env[platform_servers.PLATFORM_SERVERS_ENV] = ",".join(contract.platform_servers)
    return env
