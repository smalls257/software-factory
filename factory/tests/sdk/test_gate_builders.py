"""Tests for the gate.* builder functions in factory_sdk.dsl.phase.

Validates the SP3b shape: no_critical_issues has no params; reports_collected
takes a kwarg-only min that must be >= 1; deploy_healthy has no params.
"""

import pytest

from factory_sdk.dsl.phase import gate


def test_no_critical_issues_no_params():
    assert gate.no_critical_issues() == {"type": "no_critical_issues", "params": {}}


def test_no_critical_issues_rejects_max_retries():
    with pytest.raises(TypeError):
        gate.no_critical_issues(max_retries=2)  # type: ignore[call-arg]


def test_deploy_healthy_no_params():
    assert gate.deploy_healthy() == {"type": "deploy_healthy", "params": {}}


def test_reports_collected_default_min_is_one():
    assert gate.reports_collected() == {"type": "reports_collected", "params": {"min": 1}}


def test_reports_collected_min_kwarg_only():
    with pytest.raises(TypeError):
        gate.reports_collected(3)  # type: ignore[misc]


def test_reports_collected_min_below_one_raises():
    with pytest.raises(ValueError, match="min >= 1"):
        gate.reports_collected(min=0)


def test_reports_collected_builder_message_includes_offending_value():
    with pytest.raises(ValueError, match="got 0"):
        gate.reports_collected(min=0)

    with pytest.raises(ValueError, match="got -3"):
        gate.reports_collected(min=-3)


def test_reports_collected_rejects_timeout():
    with pytest.raises(TypeError):
        gate.reports_collected(min=2, timeout="30m")  # type: ignore[call-arg]


def test_scripted_wraps_expr_in_params():
    from factory_sdk.dsl import expr
    out = gate.scripted(expr.gate("no_critical_issues"))
    assert out == {
        "type": "scripted",
        "params": {"expr": {"op": "gate", "name": "no_critical_issues"}},
    }


def test_scripted_with_composite_expr():
    from factory_sdk.dsl import expr
    out = gate.scripted(expr.all_of(
        expr.gate("no_critical_issues"),
        expr.signal_count(name="ack", success=True, min=3),
    ))
    assert out["type"] == "scripted"
    assert out["params"]["expr"]["op"] == "all"
    assert len(out["params"]["expr"]["args"]) == 2


def test_scripted_expr_kwarg_only():
    from factory_sdk.dsl import expr
    # `expr` is positional in the signature — verify kwarg form also works.
    out = gate.scripted(expr=expr.gate("a"))
    assert out["params"]["expr"] == {"op": "gate", "name": "a"}


def test_scripted_rejects_non_dict():
    with pytest.raises(TypeError):
        gate.scripted("not-an-expr")  # type: ignore[arg-type]


def test_pull_request_merged_has_no_params():
    assert gate.pull_request_merged() == {"type": "pull_request_merged", "params": {}}
