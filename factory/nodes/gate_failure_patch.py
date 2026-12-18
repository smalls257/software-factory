"""State patch for a failed gate.

Prevents a God Method in the gate nodes: the shape of a recorded gate failure is
defined once, so retries always see the same history.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from factory.state import FactoryState

logger = logging.getLogger(__name__)




def gate_failure(
    state: "FactoryState",
    *,
    check: str,
    error: str,
    attempt: int,
) -> dict[str, Any]:
    """Return a state patch for a gate failure, appending to gate_failures."""
    logger.warning("❌ Gate failed [%s] attempt=%d:\n%s", check, attempt, error)
    prior = list(state.get("gate_failures") or [])
    prior.append({"attempt": attempt, "check": check, "error": error})
    return {
        "gate_passed": False,
        "error": f"{check.capitalize()} failed (attempt {attempt}):\n{error}",
        "gate_failures": prior,
    }
