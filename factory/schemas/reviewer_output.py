"""Pydantic output schema for the reviewer role.

The model must emit a JSON object matching this shape. `verdict` is the
routing signal — code branches on it, never on summary prose.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ReviewComment(BaseModel):
    """A single inline comment left by the reviewer."""

    file: str
    line: int
    message: str
    # Optional here because reports from runs pinned to the first reviewer version have none. The current
    # reviewer's output schema requires it, and the agent runner refuses a report without it.
    fix_by: Literal["code", "tests"] | None = None


class ReviewerOutput(BaseModel):
    """Structured output contract for the reviewer role.

    verdict drives pipeline routing:
      approve          — no blocking issues; pipeline may proceed to merge
      request_changes  — blocking issues found; pipeline creates a revision task
      needs_info       — reviewer cannot evaluate without more context; escalate
    """

    verdict: Literal["approve", "request_changes", "needs_info"]
    summary: str = Field(max_length=2000)
    comments: list[ReviewComment] = Field(default_factory=list)
    blocking_questions: list[str] = Field(default_factory=list)
