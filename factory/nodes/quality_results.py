"""The quality node's result types and their wire form.

QualityResults crosses a process boundary (the analysis runs inside the run's
sandbox and is printed as JSON), so it round-trips through `asdict` /
`from_dict` rather than a hand-maintained field list a new field can miss.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any

# The result lands in workflow state and span metadata; a repo-wide parser
# failure must not bloat either. The first entries are kept as examples, and
# the counts stay exact.
MAX_RECORDED_SKIPS = 50
MAX_REASON_CHARS = 300
_TRUNCATED = "…[truncated]"


@dataclass(frozen=True)
class QualityViolation:
    file: str
    function: str | None
    metric: str
    value: float
    threshold: float
    suggestion: str


@dataclass(frozen=True)
class SkippedFile:
    """A file one tool could not measure. Recorded, never dropped: a file that
    silently leaves the measured set reads as a clean one."""

    file: str
    tool: str
    reason: str

    @classmethod
    def of(cls, file: str, tool: str, reason: str) -> SkippedFile:
        if len(reason) > MAX_REASON_CHARS:
            reason = reason[:MAX_REASON_CHARS - len(_TRUNCATED)] + _TRUNCATED
        return cls(file, tool, reason)


def skip_record(skips: list[SkippedFile]) -> dict[str, Any]:
    """QualityResults' skip fields for every skip: capped examples, exact counts."""
    return {
        "skipped_files": skips[:MAX_RECORDED_SKIPS],
        "files_skipped": len({skip.file for skip in skips}),
        "skips_by_tool": dict(Counter(skip.tool for skip in skips)),
        "skipped_files_omitted": max(0, len(skips) - MAX_RECORDED_SKIPS),
    }


@dataclass(frozen=True)
class QualityResults:
    passed: bool
    violations: list[QualityViolation]
    summary: str
    avg_complexity: float = 0.0
    max_complexity: float = 0.0
    maintainability_index: float = 100.0
    files_analyzed: int = 0
    # First MAX_RECORDED_SKIPS skips; files_skipped (distinct files at least one
    # tool could not measure) and skips_by_tool count all of them.
    skipped_files: list[SkippedFile] = field(default_factory=list)
    files_skipped: int = 0
    skips_by_tool: dict[str, int] = field(default_factory=dict)
    skipped_files_omitted: int = 0  # skips beyond the cap, counted but not listed

    def to_feedback(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "violations": [asdict(v) for v in self.violations],
            "summary": self.summary,
            "files_skipped": self.files_skipped,
            "skips_by_tool": self.skips_by_tool,
            "skipped_files_omitted": self.skipped_files_omitted,
            "skipped_files": [asdict(skip) for skip in self.skipped_files],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QualityResults:
        return cls(**{
            **data,
            "violations": [QualityViolation(**v) for v in data["violations"]],
            "skipped_files": [SkippedFile(**s) for s in data.get("skipped_files", [])],
        })
