"""Write-side shape of an agent definition's attachments and read-only paths.

Reads stay tolerant (old rows exist); writes are strict so an unknown key is a 422 at the
door instead of a name the pin hydrator silently never reads (Silent Fallback).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, field_validator

from ..core.engines import KNOWN_ENGINES, unknown_engine_ids


class AgentSkills(BaseModel):
    """C1: the only keys an agent's `skills` object may carry."""

    model_config = ConfigDict(extra="forbid")

    names: list[str] | None = None
    prompts: list[str] | None = None
    mcp_servers: list[str] | None = None
    plugins: list[str] | None = None
    tools: list[str] | None = None
    pi_extension: str | None = None
    pi_tools: list[str] | None = None


class AgentExecutionEnvironment(BaseModel):
    """C2: `readonly` is a path list (["."] is the whole workspace); booleans are rejected."""

    model_config = ConfigDict(extra="allow")

    readonly: list[str] | None = None
    # A constraint, not a choice: engines this agent can run on. None means any.
    engines: list[str] | None = None

    @field_validator("engines")
    @classmethod
    def _engines_are_known_and_non_empty(cls, value):
        # An empty list would mean "supports no engine", which can never run; absent means any.
        if value is None:
            return value
        if not value or unknown_engine_ids(value):
            raise ValueError(f"engines must be a non-empty list drawn from {list(KNOWN_ENGINES)}")
        return value
