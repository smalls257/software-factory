"""Input shape crossing the C#/Python boundary for one Pin cycle.

WHY NO PIN FETCH FIELD: the orchestrator resolves the pin once before cycle 0
and passes the closure down as data. There is deliberately no pins URL and no
loop ref here -- a mid-run re-resolve is unreachable by construction.

WHY THIS FILE LIVES OUTSIDE factory.composition: both the composition core and the runtime
substrate (cycle_provider_env, sandbox_creation, ...) read this shape. Parked under the core,
every substrate import of it broke SF-CORE-R001's "substrate does not import the core" contract
(.importlinter); a neutral plain-dataclass module lets both sides depend downward on it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class LoopCycleInput:
    RunId: str
    PinId: str
    ContentHash: str
    CycleNumber: int
    Closure: dict
    Carry: dict[str, Any] = field(default_factory=dict)
    TaskId: str | None = None
    Repo: str = ""
    RepoUrl: str | None = None
    Description: str = ""
    ProjectId: str | None = None
    ContextFilePath: str | None = None
    ContextId: str | None = None
    RedisUrl: str | None = None
    ContextServiceUrl: str | None = None
    AgentProvider: str | None = None
    Model: str | None = None
    ProviderEnvVars: dict[str, str] | None = None
    SourceBranch: str | None = None
    Stack: str | None = None
    EnvName: str = ""
    ExecutionTrust: str = "trusted"
    GithubIssueNumber: int | None = None
    JiraIssueKey: str | None = None
    ResetToSha: str | None = None
    ResumeNodeId: str | None = None
    StateJson: dict[str, Any] = field(default_factory=dict)
    LoopName: str = ""
    BoundParams: dict[str, Any] = field(default_factory=dict)
    SandboxMode: str | None = None
