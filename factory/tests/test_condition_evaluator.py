from __future__ import annotations

import pytest
from factory.condition_evaluator import evaluate_condition


def test_always_true():
    assert evaluate_condition({"always": True}, {}) is True


def test_eq_match():
    assert evaluate_condition({"field": "gate_passed", "op": "eq", "value": True}, {"gate_passed": True}) is True


def test_eq_no_match():
    assert evaluate_condition({"field": "gate_passed", "op": "eq", "value": True}, {"gate_passed": False}) is False


def test_neq():
    assert evaluate_condition({"field": "error", "op": "neq", "value": None}, {"error": "fail"}) is True


def test_gt():
    assert evaluate_condition({"field": "attempt", "op": "gt", "value": 3}, {"attempt": 4}) is True
    assert evaluate_condition({"field": "attempt", "op": "gt", "value": 3}, {"attempt": 3}) is False


def test_gte():
    assert evaluate_condition({"field": "attempt", "op": "gte", "value": 3}, {"attempt": 3}) is True


def test_lt():
    assert evaluate_condition({"field": "pr_risk_score", "op": "lt", "value": 0.5}, {"pr_risk_score": 0.3}) is True


def test_lte():
    assert evaluate_condition({"field": "attempt", "op": "lte", "value": 3}, {"attempt": 3}) is True
    assert evaluate_condition({"field": "attempt", "op": "lte", "value": 3}, {"attempt": 4}) is False


def test_is_null():
    assert evaluate_condition({"field": "error", "op": "is_null"}, {"error": None}) is True
    assert evaluate_condition({"field": "error", "op": "is_null"}, {}) is True
    assert evaluate_condition({"field": "error", "op": "is_null"}, {"error": "oops"}) is False


def test_is_not_null():
    assert evaluate_condition({"field": "error", "op": "is_not_null"}, {"error": "oops"}) is True
    assert evaluate_condition({"field": "error", "op": "is_not_null"}, {"error": None}) is False


def test_contains_string():
    assert evaluate_condition({"field": "pr_classification", "op": "contains", "value": "merge"}, {"pr_classification": "auto_merge"}) is True


def test_contains_array():
    assert evaluate_condition({"field": "tags", "op": "contains", "value": "urgent"}, {"tags": ["urgent", "bug"]}) is True


def test_not_contains():
    assert evaluate_condition({"field": "tags", "op": "not_contains", "value": "urgent"}, {"tags": ["bug"]}) is True


def test_is_empty():
    assert evaluate_condition({"field": "pr_risk_reasons", "op": "is_empty"}, {"pr_risk_reasons": []}) is True
    assert evaluate_condition({"field": "error", "op": "is_empty"}, {"error": ""}) is True


def test_is_not_empty():
    assert evaluate_condition({"field": "pr_risk_reasons", "op": "is_not_empty"}, {"pr_risk_reasons": ["risk"]}) is True


def test_and_compound():
    cond = {
        "and": [
            {"field": "error", "op": "is_not_null"},
            {"field": "attempt", "op": "lte", "value": 3},
        ]
    }
    assert evaluate_condition(cond, {"error": "fail", "attempt": 2}) is True
    assert evaluate_condition(cond, {"error": "fail", "attempt": 4}) is False
    assert evaluate_condition(cond, {"error": None, "attempt": 1}) is False


def test_or_compound():
    cond = {
        "or": [
            {"field": "gate_passed", "op": "eq", "value": True},
            {"field": "attempt", "op": "gt", "value": 3},
        ]
    }
    assert evaluate_condition(cond, {"gate_passed": True, "attempt": 1}) is True
    assert evaluate_condition(cond, {"gate_passed": False, "attempt": 4}) is True
    assert evaluate_condition(cond, {"gate_passed": False, "attempt": 1}) is False


def test_description_returns_none():
    result = evaluate_condition({"description": "passed"}, {})
    assert result is None


def test_unknown_condition_returns_false():
    assert evaluate_condition({}, {}) is False


# Resolver-name dispatch — required because seed_blueprints writes edges as
# {"<resolver_name>": True} and the standard graph does not encode field/op.
def test_named_resolver_no_error_happy_path():
    assert evaluate_condition({"no_error": True}, {"error": None}) is True
    assert evaluate_condition({"no_error": True}, {"error": "boom"}) is False


def test_named_resolver_error_with_retries_left():
    assert evaluate_condition({"error_with_retries_left": True},
                              {"error": "boom", "attempt": 1}) is True
    assert evaluate_condition({"error_with_retries_left": True},
                              {"error": None, "attempt": 1}) is False


def test_named_resolver_error_retries_exhausted():
    assert evaluate_condition({"error_retries_exhausted": True},
                              {"error": "boom", "attempt": 5}) is True


def test_named_resolver_unknown_returns_false():
    # An unrecognised resolver name must not match — fall through to default
    # so seed bugs surface as graph errors rather than silent True/False.
    assert evaluate_condition({"not_a_resolver_xyz": True}, {}) is False
