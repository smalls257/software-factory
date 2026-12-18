"""Tests for edge context wiring in publisher calls."""

from __future__ import annotations

from factory.pipeline.graph import EdgeDef, NodeDef, PipelineGraph
from factory.pipeline.step_policy import _resolve_edge_context

_FIXTURE_GRAPH = PipelineGraph(
    entry="coder",
    nodes=[
        NodeDef(id="coder", type="work"),
        NodeDef(id="quality", type="decision"),
        NodeDef(id="gate", type="decision"),
        NodeDef(id="escalate", type="terminal"),
    ],
    edges=[
        EdgeDef(source="coder", target="quality", condition="no error", style="default"),
        EdgeDef(source="quality", target="gate", condition="quality passed", style="default"),
        EdgeDef(source="gate", target="coder", condition="failed, retries left", style="retry"),
        EdgeDef(source="gate", target="escalate", condition="failed, max retries", style="escalation"),
    ],
)


def test_resolve_edge_context_happy_path():
    """_resolve_edge_context returns condition and style for a known edge."""
    condition, style = _resolve_edge_context(_FIXTURE_GRAPH, "coder", "quality")
    assert condition == "no error"
    assert style == "default"


def test_resolve_edge_context_retry():
    condition, style = _resolve_edge_context(_FIXTURE_GRAPH, "gate", "coder")
    assert condition == "failed, retries left"
    assert style == "retry"


def test_resolve_edge_context_unknown_edge():
    condition, style = _resolve_edge_context(_FIXTURE_GRAPH, "coder", "nonexistent")
    assert condition == ""
    assert style == ""
