"""Unit tests for factory/nodes/_shared.py observability helpers.

update_agent_span previously swallowed export failures with a bare
`except Exception: pass` — a lost Langfuse trace was invisible. Match the
shape already used by _record_span_output in temporal_activities/__init__.py:
log the exception type and continue (losing a trace must not fail a run).
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from factory.nodes._shared import update_agent_span


def _agent_result(succeeded=True, text="done", tokens=10, status="completed"):
    return SimpleNamespace(succeeded=succeeded, text=text, tokens=tokens, status=status)


def test_update_agent_span_logs_export_failure_instead_of_swallowing_it(caplog):
    """A broken Langfuse client must show up as a warning, not vanish silently."""
    broken_client = SimpleNamespace(
        update_current_span=lambda **kwargs: (_ for _ in ()).throw(ConnectionError("boom"))
    )
    with (
        patch("factory.nodes.trace_spans.get_client", return_value=broken_client),
        caplog.at_level("WARNING", logger="factory.nodes._shared"),
    ):
        update_agent_span(_agent_result())

    assert any("ConnectionError" in r.message for r in caplog.records)


def test_update_agent_span_still_returns_when_no_client():
    """No Langfuse client configured is the normal (not exceptional) case — no log noise."""
    with patch("factory.nodes.trace_spans.get_client", return_value=None):
        update_agent_span(_agent_result())  # must not raise
