"""The two reasons a risk score is replaced by a route to human review instead of a node failure."""
from __future__ import annotations

import logging
from typing import Any

from factory.nodes.pull_request_verdict import _verdict_patch

logger = logging.getLogger(__name__)


def human_review_for_invalid_policy(exc: Exception) -> dict[str, Any]:
    # Policy parse failure is a legitimate "route to human review" path,
    # not a node failure. Surfacing it via state['error'] makes the run
    # terminal-Failed even after the human approves and the PR merges
    # (Leaky Narrative: error conflates "this node hit a problem" with
    # "the whole run failed"). The reason already lives in
    # pr_risk_reasons + logs, and the graph routes via pr_classification.
    logger.warning("score_pull_request_risk: invalid merge policy — %s", exc)
    return _verdict_patch("needs_human_review", 1.0, [f"Invalid merge policy: {exc}"])


def human_review_for_unreadable_pull_request(exc: Exception) -> dict[str, Any]:
    # Fail closed: a pull request GitHub will not describe is not scored against defaults.
    logger.warning("score_pull_request_risk: could not read the pull request from GitHub — %s", exc)
    return _verdict_patch("needs_human_review", 1.0, [f"Could not read the pull request from GitHub: {exc}"])
