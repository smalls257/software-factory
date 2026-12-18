"""Pydantic output schema for the test_writer role.

`status` is the routing signal — code branches on it, never on summary prose.
A "blocked" status means the agent found a prerequisite missing (e.g. no interface
for the service under test) and the pipeline should escalate rather than continue.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class TestWriterOutput(BaseModel):
    """Structured output contract for the test_writer role.

    status drives pipeline routing:
      done     — tests written and passing; pipeline may proceed to review
      blocked  — prerequisite missing (see blocker field); pipeline should escalate
    """

    status: Literal["done", "blocked"]
    summary: str = Field(max_length=2000)
    files_changed: list[str] = Field(default_factory=list)
    tests_added: int = 0
    blocker: str | None = None
