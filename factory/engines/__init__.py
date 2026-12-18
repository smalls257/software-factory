"""Run-time engine choice: neutral contracts between the worker and each engine.

Importing this package must stay free of Docker, Redis, subprocess and HTTP modules so the
contract types pass the Airplane Test (design: docs/design/runtime-engine-choice.md, 4.5).
"""

from factory.engines.interfaces import (
    ENGINES,
    EngineAdapter,
    bash_bounds_env,
    classify_failure,
    engine_env,
    engine_for_node,
    engine_support,
    launch_plan,
    neutral_agent_contract,
    require_run_supported,
    submit_server_config,
)
from factory.engines.types import (
    ENGINE_NAMES,
    AgentContract,
    EngineBlock,
    EngineName,
    EngineSupport,
    EngineToolchain,
    FailureKind,
    LaunchPlan,
    OutputContract,
    ResolvedEngine,
    ToolchainManifest,
)

__all__ = [
    "ENGINES", "ENGINE_NAMES", "AgentContract", "EngineAdapter", "EngineBlock", "EngineName",
    "EngineSupport", "EngineToolchain", "FailureKind", "LaunchPlan", "OutputContract",
    "ResolvedEngine", "ToolchainManifest", "bash_bounds_env", "classify_failure", "engine_env",
    "engine_for_node", "engine_support", "launch_plan", "neutral_agent_contract",
    "require_run_supported", "submit_server_config",
]
