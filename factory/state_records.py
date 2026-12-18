"""The review and gate records a run's state carries; factory.state re-exports them."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ReviewFinding(BaseModel):
    policy_id: str = ""
    confidence: float = 0.0
    severity: str | None = None
    description: str = ""
    file: str | None = None
    line: int | None = None
    suggestion: str | None = None
    # Who must act. Absent only on findings recorded before the reviewer had to say; request_rework then reads the file.
    fix_by: Literal["code", "tests"] | None = None


class GateCheck(BaseModel):
    """Result of a single gate check (build, lint, test, etc.)."""
    name: str = ""              # "dotnet build", "go vet", "pytest"
    passed: bool = True
    summary: str = ""           # "45 passed, 2 skipped"


class GateResult(BaseModel):
    attempt: int = 0
    check: str = ""
    error: str = ""
