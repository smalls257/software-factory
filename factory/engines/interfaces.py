"""Worker interfaces frozen by slice S0 (design 4.5). Later slices replace the bodies.

Signatures are the contract: callers build against them before the implementations land, so a
body that quietly returned a default would be a Silent Fallback. They raise instead.
"""

from __future__ import annotations

from typing import Protocol

from factory.engines.types import (
    AgentContract,
    EngineName,
    EngineSupport,
    EngineToolchain,
    FailureKind,
    LaunchPlan,
)
from factory.result import Result


class EngineAdapter(Protocol):
    """One engine's side of dispatch; adding an engine is a new adapter, not a dispatch edit."""

    name: EngineName

    def launch_plan(self, contract: AgentContract, toolchain: EngineToolchain) -> Result[LaunchPlan]: ...

    def classify_failure(self, status: str, provider_errors: list[str], stderr: str) -> FailureKind: ...


ENGINES: dict[EngineName, EngineAdapter] = {}


def engine_for_node(node_config: dict) -> Result[EngineName]:  # S5
    from factory.engines import selection  # lazy: keeps `import factory.engines` free of worker modules
    return selection.engine_for_node(node_config)


def engine_env(node_config: dict, engine: EngineName) -> Result[dict[str, str]]:  # S5
    from factory import provider_binding  # lazy: the env builder lives beside the provider lookups
    return provider_binding.engine_env(node_config, engine)


def neutral_agent_contract(node_config: dict) -> Result[AgentContract]:  # S6
    from factory.engines import contract  # lazy, as the S5 delegations are
    return contract.neutral_agent_contract(node_config)


def launch_plan(contract: AgentContract, engine: EngineName, toolchain: EngineToolchain) -> Result[LaunchPlan]:  # S6
    from factory.engines import launch  # lazy, as the S5 delegations are
    return launch.launch_plan(contract, engine, toolchain)


def submit_server_config(contract: AgentContract, toolchain: EngineToolchain) -> dict:  # S7
    from factory.engines import submit_staging  # lazy, as the S5 delegations are
    return submit_staging.submit_server_config(contract, toolchain)


def bash_bounds_env() -> dict[str, str]:  # S8
    from factory.engines import bash_bounds  # lazy, as the S5 delegations are
    return bash_bounds.bash_bounds_env()


def classify_failure(engine: EngineName, status: str, provider_errors: list[str], stderr: str) -> FailureKind:  # S9
    from factory.engines import failure  # lazy, as the S5 delegations are
    return failure.classify_failure(engine, status, provider_errors, stderr)


def engine_support(image: str | None, binaries: dict[EngineName, str]) -> Result[EngineSupport]:  # S10, one per driver
    from factory.agent_workspace import dispatcher  # the active sandbox driver answers for its own engines
    return dispatcher.engine_support(image, binaries)


def require_run_supported(closure: dict, support: EngineSupport) -> None:  # S10
    from factory.engines import support_check
    support_check.require_run_supported(closure, support)
