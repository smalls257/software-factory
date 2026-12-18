from __future__ import annotations

from pydantic import BaseModel


class PullRequestRiskOutput(BaseModel):
    significant: bool
    reason: str
