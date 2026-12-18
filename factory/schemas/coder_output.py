"""Pydantic output schema for the coder role.

`status` is the routing signal — code branches on it, never on summary prose.
A "cannot_proceed" status means the agent hit a blocker (missing context,
ambiguous requirements, unresolvable compile error) and the pipeline should
escalate rather than proceeding to the gate.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class CoderOutput(BaseModel):
    """Structured output contract for the coder role.

    status drives pipeline routing:
      done            — implementation complete; dotnet build passes; proceed to gate
      cannot_proceed  — blocker encountered; pipeline should escalate (see blocker field)
    """

    status: Literal["done", "cannot_proceed"]
    summary: str = Field(max_length=2000)
    files_changed: list[str] = Field(default_factory=list)
    blocker: str | None = None
