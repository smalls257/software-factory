"""Agent and gate facts recorded on the current Langfuse span.

Prevents an Infected Core: nodes report results through these three calls instead
of importing the tracing client, and an export failure never fails the run.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from factory.observability import get_client

if TYPE_CHECKING:
    from factory.agent_backend import AgentResult

logger = logging.getLogger(__name__)



def update_agent_span(result: "AgentResult") -> None:
    """Record an agent result on the current Langfuse span."""
    client = get_client()
    if not client:
        return
    try:
        client.update_current_span(
            output={
                "output": result.text,
                "tokens": result.tokens,
                "status": result.status,
            },
            level="DEFAULT" if result.succeeded else "WARNING",
        )
    except Exception as exc:
        logger.warning("Langfuse span export failed (%s); run continues", type(exc).__name__)


def update_gate_span(*, check: str, error: str, attempt: int) -> None:
    """Record a gate failure on the current Langfuse span."""
    client = get_client()
    if not client:
        return
    try:
        client.update_current_span(
            output={"check": check, "attempt": attempt, "error": error},
            level="WARNING",
        )
    except Exception:
        pass


def emit_gate_scores(*, passed: bool) -> None:
    """Emit gate pass/fail scores to the current Langfuse span and trace."""
    client = get_client()
    if not client:
        return
    try:
        client.score_current_span(name="gate_passed", value=float(passed))
        client.score_current_trace(name="test_pass_rate", value=float(passed))
    except Exception:
        pass
