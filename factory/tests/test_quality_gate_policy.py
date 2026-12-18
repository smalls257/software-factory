"""Quality analyzer failure signals machinery failure instead of faking pass."""

from __future__ import annotations

from unittest.mock import patch

from factory.nodes.check_code_quality import check_code_quality_node
from factory.state import FactoryState


def _state(**kw) -> FactoryState:
    base = dict(task="t", repo="o/r", workspace="/tmp/ws", branch="b", blueprint="x")
    base.update(kw)
    return FactoryState(**base)


def test_container_analysis_failure_is_could_not_run_with_no_coder_feedback():
    from factory.nodes.quality_sandbox import QualityAnalysisUnavailable
    state = _state(container_id="c123")
    with patch("factory.nodes.check_code_quality._get_changed_files", return_value=["/w/a.py"]), \
         patch("factory.nodes.check_code_quality._run_analysis",
               side_effect=QualityAnalysisUnavailable("container exec failed")):
        out = check_code_quality_node(state)

    assert out["quality_passed"] is False   # do not fake a pass
    assert out["quality_feedback"] is None  # the coder cannot fix a broken analyzer
    # Tracker #76: the analyzer itself failing to run is infra, distinct from
    # a real quality verdict.
    assert (out["check_outcome"], out["error_category"]) == ("could_not_run", "infra")


def test_quality_nodedef_declares_fail_closed():
    from factory.gate_policy import GatePolicy, resolve_gate_policy
    from factory.node_executor import node_def_for_declared_policy
    q = node_def_for_declared_policy("check_code_quality", None)
    assert resolve_gate_policy(q) is GatePolicy.FAIL_CLOSED
