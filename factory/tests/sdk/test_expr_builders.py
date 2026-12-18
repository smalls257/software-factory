"""Tests for factory_sdk.dsl.expr — typed AST builders for scripted gate.

Mirrors factory/tests/internal_sdk/test_gate_builders.py shape: validates
kwarg-only signatures, builder return shapes, and ValueError on invalid input.
"""

import pytest

from factory_sdk.dsl import expr


def test_signal_count_min_only():
    assert expr.signal_count(name="ack", min=3) == {
        "op": "signal_count", "name": "ack", "min": 3,
    }


def test_signal_count_max_only():
    assert expr.signal_count(name="ack", max=5) == {
        "op": "signal_count", "name": "ack", "max": 5,
    }


def test_signal_count_success_filter():
    assert expr.signal_count(name="ack", success=True, min=1) == {
        "op": "signal_count", "name": "ack", "success": True, "min": 1,
    }


def test_signal_count_requires_min_or_max():
    with pytest.raises(ValueError, match="min or max"):
        expr.signal_count(name="ack")


def test_signal_count_rejects_max_less_than_min():
    with pytest.raises(ValueError, match="max"):
        expr.signal_count(name="ack", min=5, max=2)


def test_signal_count_rejects_negative_min():
    with pytest.raises(ValueError, match="min"):
        expr.signal_count(name="ack", min=-1)


def test_signal_count_rejects_negative_max():
    with pytest.raises(ValueError, match="max"):
        expr.signal_count(name="ack", max=-1)


def test_signal_count_name_kwarg_only():
    with pytest.raises(TypeError):
        expr.signal_count("ack", min=1)  # type: ignore[misc]


def test_gate_returns_shape():
    assert expr.gate("no_critical_issues") == {
        "op": "gate", "name": "no_critical_issues",
    }


def test_gate_rejects_empty_name():
    with pytest.raises(ValueError, match="name"):
        expr.gate("")


def test_gate_rejects_scripted_recursion():
    with pytest.raises(ValueError, match="recursion"):
        expr.gate("scripted")


def test_all_of_one_arg():
    assert expr.all_of(expr.gate("no_critical_issues")) == {
        "op": "all",
        "args": [{"op": "gate", "name": "no_critical_issues"}],
    }


def test_all_of_two_args():
    out = expr.all_of(
        expr.gate("no_critical_issues"),
        expr.signal_count(name="ack", min=1),
    )
    assert out["op"] == "all"
    assert len(out["args"]) == 2


def test_all_of_rejects_zero_args():
    with pytest.raises(ValueError, match="at least one"):
        expr.all_of()


def test_any_of_rejects_zero_args():
    with pytest.raises(ValueError, match="at least one"):
        expr.any_of()


def test_any_of_returns_shape():
    out = expr.any_of(expr.gate("a"), expr.gate("b"))
    assert out == {
        "op": "any",
        "args": [
            {"op": "gate", "name": "a"},
            {"op": "gate", "name": "b"},
        ],
    }
