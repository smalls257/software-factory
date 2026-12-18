"""Frozen data shapes shared by every engine slice. No behavior, no I/O (Buffer)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal, Mapping

EngineName = Literal["pi", "cli"]

# Ids are neutral on purpose: a vendor name here would make every engine swap a code edit.
ENGINE_NAMES: tuple[EngineName, ...] = ("pi", "cli")

# A launch plan carries the submit file as a workspace-relative path under this key; the caller anchors it.
OUTPUT_FILE_ENV = "FACTORY_OUTPUT_FILE"


class FailureKind(str, Enum):
    """Retry classification: only TRANSIENT is worth another attempt (D10)."""

    TRANSIENT = "transient"
    PERMANENT = "permanent"


@dataclass(frozen=True)
class ResolvedEngine:
    """The pin's per-node stamp: `config.resolved_engine` (D2)."""

    name: EngineName


@dataclass(frozen=True)
class EngineBlock:
    """One entry of a provider's `engines` map (D3). `bin` is required for `cli` only."""

    env_vars: Mapping[str, str] = field(default_factory=dict)
    provider_family: str | None = None
    bin: str | None = None


@dataclass(frozen=True)
class OutputContract:
    """What the agent must submit. One schema serves both engines (D4)."""

    submit_tool: str
    output_file: str
    description: str | None = None
    schema: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class AgentContract:
    """Engine-neutral view of an agent definition, whatever shape it was authored in."""

    name: str
    tools: tuple[str, ...]
    output: OutputContract | None = None
    readonly: tuple[str, ...] = ()
    unix_user: str | None = None
    max_retries: int = 0
    # None means "any engine"; an empty tuple would mean "none", which is never valid.
    engines: tuple[EngineName, ...] | None = None
    # Legacy `skills.pi_extension`, kept as data so `pi` loads it as before and `cli` can refuse a custom one (D4).
    pi_extension: str | None = None
    # Whether this run attaches MCP servers from its artifacts: a run fact, set as `readonly` is.
    uses_run_mcp_servers: bool = False
    # Platform MCP servers granted to this agent (`platform_servers.SERVERS` keys), offered on every engine.
    platform_servers: tuple[str, ...] = ()


@dataclass(frozen=True)
class EngineToolchain:
    """One engine's entry in a sandbox manifest (D7). Never carries a binary name."""

    version: str
    home: str
    artifact_root: str
    mcp_adapter: str | None = None


@dataclass(frozen=True)
class ToolchainManifest:
    """The whole `/etc/factory/engines.json` document."""

    schema: int
    analysis_python: str
    engines: Mapping[EngineName, EngineToolchain]


@dataclass(frozen=True)
class EngineSupport:
    """What one sandbox can run, as declared (or probed) by its driver."""

    source: str
    toolchains: Mapping[EngineName, EngineToolchain]


@dataclass(frozen=True)
class LaunchPlan:
    """An engine's launch, reduced to facts the conformance suite can compare."""

    engine: EngineName
    capabilities: tuple[str, ...]
    submit_tool: str | None
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
