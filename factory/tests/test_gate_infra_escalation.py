"""A gate whose own tooling is unavailable escalates to a human with the cause.

Before this, the quality gate's fail_closed patch read as an ordinary
"quality failed" verdict: the run routed back to the coder with feedback
("quality analyser not installed: lizard") no agent can act on, burned every
retry, then waved the code on to test_writer unmeasured.
"""

from __future__ import annotations

from dataclasses import dataclass
from unittest.mock import patch

import pytest

from factory.failure_category import INFRA
from factory.gate_policy import (
    GateInfraUnavailable,
    GatePolicy,
    apply_gate_policy_on_failure,
)
from factory.pipeline.graph import EdgeDef, NodeDef, PipelineGraph
from factory.state import FactoryState


@dataclass
class _GateDef:
    id: str = "quality"
    type: str = "decision"
    gate_policy: GatePolicy | None = GatePolicy.FAIL_CLOSED


def _infra_error(cause: str = "quality analyser not installed: lizard") -> GateInfraUnavailable:
    return GateInfraUnavailable(
        cause,
        pass_patch={"quality_passed": True},
        fail_patch={"quality_passed": False, "quality_attempt": 1},
    )


def _raise(exc: Exception):
    def node(_state):
        raise exc
    return node


def _state(**kw) -> FactoryState:
    base = dict(task="t", repo="o/r", workspace="/tmp/ws", branch="b", blueprint="x")
    base.update(kw)
    return FactoryState(**base)


# ── the policy seam stamps the infra cause ────────────────────────────────────

def test_fail_closed_infra_failure_carries_an_explicit_infra_cause():
    out = apply_gate_policy_on_failure(_raise(_infra_error()), _GateDef(), {})

    assert out["quality_passed"] is False
    assert out["error_category"] == INFRA
    assert "lizard" in out["gate_infra_failure"]
    assert "quality" in out["gate_infra_failure"]
    assert "lizard" in out["error"]


def test_fail_open_infra_failure_is_the_operators_declared_pass():
    out = apply_gate_policy_on_failure(
        _raise(_infra_error()), _GateDef(gate_policy=GatePolicy.FAIL_OPEN), {},
    )
    assert out == {"quality_passed": True}


# ── routing: the walker's one chokepoint escalates ────────────────────────────

def _after_quality(patch: dict, **kw) -> dict:
    return _state(**kw).model_copy(update=patch).model_dump()


def test_quality_infra_failure_escalates_instead_of_feeding_the_coder():
    out = apply_gate_policy_on_failure(_raise(_infra_error()), _GateDef(), {})
    assert _catalog_shaped_graph().resolve_next("quality", _after_quality(out)) == "escalate"


def test_an_ordinary_quality_violation_still_goes_to_the_coder():
    verdict = {"quality_passed": False, "quality_attempt": 1, "quality_feedback": {"summary": "cc 20"}}
    assert _catalog_shaped_graph().resolve_next("quality", _after_quality(verdict)) == "coder"


def _catalog_shaped_graph() -> PipelineGraph:
    """Node types derived from topology, as both live walkers build them."""
    return PipelineGraph(
        entry="coder",
        nodes=[NodeDef(id="coder", type="work"), NodeDef(id="quality", type="work"),
               NodeDef(id="test_writer", type="work"), NodeDef(id="escalate", type="terminal")],
        edges=[
            EdgeDef(source="coder", target="quality"),
            EdgeDef(source="coder", target="escalate", style="escalation",
                    resolve=lambda s: bool(s.get("error"))),
            EdgeDef(source="quality", target="test_writer", resolve=lambda s: s.get("quality_passed")),
            EdgeDef(source="quality", target="coder", style="feedback",
                    resolve=lambda s: not s.get("quality_passed")),
            EdgeDef(source="test_writer", target="END"),
        ],
    )


def test_a_catalog_graph_with_no_quality_escalation_edge_still_escalates():
    """The route is the platform's, not each blueprint's: this graph declares
    no quality -> escalate edge at all."""
    out = apply_gate_policy_on_failure(_raise(_infra_error()), _GateDef(), {})
    assert _catalog_shaped_graph().resolve_next("quality", _after_quality(out)) == "escalate"


def test_a_graph_with_no_escalation_terminal_fails_the_run_naming_the_cause():
    graph = PipelineGraph(
        entry="quality",
        nodes=[NodeDef(id="quality", type="work"), NodeDef(id="coder", type="work")],
        edges=[EdgeDef(source="quality", target="coder"), EdgeDef(source="coder", target="END")],
    )
    out = apply_gate_policy_on_failure(_raise(_infra_error()), _GateDef(), {})
    with pytest.raises(RuntimeError, match="lizard"):
        graph.resolve_next("quality", _after_quality(out))


def test_the_escalation_terminal_itself_is_not_rerouted_to_itself():
    out = apply_gate_policy_on_failure(_raise(_infra_error()), _GateDef(), {})
    with pytest.raises(RuntimeError, match="No outbound edge"):
        _catalog_shaped_graph().resolve_next("escalate", _after_quality(out))


# ── the quality node classifies its machinery failure as infra ────────────────

def test_quality_analysis_unavailable_is_could_not_run_in_the_infra_category():
    from factory.nodes.check_code_quality import check_code_quality_node
    from factory.nodes.quality_sandbox import QualityAnalysisUnavailable

    with patch("factory.nodes.check_code_quality._get_changed_files", return_value=["/w/a.py"]), \
         patch("factory.nodes.check_code_quality._run_analysis",
               side_effect=QualityAnalysisUnavailable("FACTORY_ANALYSIS_PYTHON unset")):
        out = check_code_quality_node(_state(container_id="c1"))

    assert out["check_outcome"] == "could_not_run"
    assert out["error_category"] == INFRA
    assert "FACTORY_ANALYSIS_PYTHON" in out["error"]
    assert "gate_infra_failure" not in out


def test_escalation_report_shows_the_infra_cause():
    from factory.nodes.publish_failed_work import _format_failure_report

    out = apply_gate_policy_on_failure(_raise(_infra_error()), _GateDef(), {})
    report = _format_failure_report(_state().model_copy(update=out))
    assert "quality analyser not installed: lizard" in report
