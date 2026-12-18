"""The `cli` engine's launch plan, built from the neutral contract and the sandbox's toolchain.

Violation prevented: Silent Fallback. A custom `pi_extension` has no schema the `cli` engine can
advertise, and before this module that agent launched anyway with its submit contract quietly
dropped. A contract this engine cannot honor is an `Err` that names why (design 6.3). The tool
restriction stays with the backend, which derives it from the same capability names; the plan
reports those names and carries no duplicate flags.
"""

from __future__ import annotations

from factory.agents.tool_policy import UnknownToolError, engine_tool_flags, permitted_tools
from factory.engines import interfaces
from factory.engines.contract import AGENT_CONTRACT_NOT_NEUTRAL
from factory.engines import platform_servers
from factory.engines.types import OUTPUT_FILE_ENV, AgentContract, EngineToolchain, LaunchPlan
from factory.result import Err, Ok, Result


def plan(contract: AgentContract, toolchain: EngineToolchain) -> Result[LaunchPlan]:
    """What `cli` is launched with for this contract, or why it refuses it."""
    del toolchain  # the cli engine has no toolchain-derived flags; its home and artifact root are used elsewhere
    refusal = _refusal(contract)
    if refusal:
        return Err(refusal)
    try:
        # Validated here so the refusal precedes any sandbox; the backend applies these flags from the same names.
        engine_tool_flags(list(contract.tools), readonly="." in contract.readonly, engine="cli")
    except UnknownToolError as exc:
        return Err(str(exc))
    return Ok(LaunchPlan(
        engine="cli", capabilities=permitted_tools(contract.tools, readonly="." in contract.readonly),
        submit_tool=contract.output.submit_tool if contract.output else None, env=_env(contract),
    ))


def _refusal(contract: AgentContract) -> str | None:
    has_schema = contract.output is not None and contract.output.schema is not None
    if contract.pi_extension and not has_schema:
        return (f"{AGENT_CONTRACT_NOT_NEUTRAL}: pi_extension {contract.pi_extension!r} is a custom extension "
                "with no declared output_contract.schema; it can only load on the pi engine")
    return None


def _env(contract: AgentContract) -> dict[str, str]:
    env = dict(interfaces.bash_bounds_env())
    if contract.output and contract.output.output_file:
        env[OUTPUT_FILE_ENV] = contract.output.output_file
    if contract.platform_servers:
        env[platform_servers.PLATFORM_SERVERS_ENV] = ",".join(contract.platform_servers)
    return env
