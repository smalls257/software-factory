"""A pull request title that says what the task is, in one line."""

from __future__ import annotations

import re

_SCAFFOLD_LABELS = {
    "goal", "goals", "summary", "task", "objective",
    "description", "context", "overview", "requirement", "requirements",
}
_MARKDOWN_PREFIX = re.compile(r"^\s*(?:[#>\-*]+\s*|\d+[.)]\s+)")


def title_from_task(task: str) -> str:
    """First line of the goal that describes the change, not its formatting."""
    for line in task.splitlines():
        candidate = _MARKDOWN_PREFIX.sub("", line).strip().strip("*_`")
        if candidate and candidate.rstrip(":").casefold() not in _SCAFFOLD_LABELS:
            return candidate[:200]
    return "untitled change"
