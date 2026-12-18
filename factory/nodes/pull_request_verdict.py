"""The routed state keys and persisted evidence for a pull request risk verdict.

Prevents a Black Box: routing keys and run_steps evidence come from one builder, so
what the graph routed on and what was recorded cannot disagree.
"""

from __future__ import annotations

from typing import Any


def _verdict_patch(
    classification: str,
    risk_score: float,
    reasons: list[str],
    lines_changed: int | None = None,
) -> dict[str, Any]:
    """Build the routed pr_* state keys and the persisted step evidence together.

    One source for both, so the run_steps row cannot disagree with the verdict
    the graph routed on. lines_changed stays out of state when unknown (the
    policy-error path), but is recorded as None in the evidence.
    """
    patch: dict[str, Any] = {
        "pr_classification": classification,
        "pr_risk_score": risk_score,
        "pr_risk_reasons": reasons,
        "step_evidence": {
            "classification": classification,
            "risk_score": risk_score,
            "risk_reasons": reasons,
            "lines_changed": lines_changed,
        },
    }
    if lines_changed is not None:
        patch["lines_changed"] = lines_changed
    return patch
