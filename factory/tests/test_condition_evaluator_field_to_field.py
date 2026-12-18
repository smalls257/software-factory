"""Field-to-field predicates ship with no live author (design §3, fork 2).
That is exactly why they are tested directly: an unexercised routing arm is
only discovered when a run takes it wrongly."""
import pytest

from factory.condition_evaluator import evaluate_condition


def test_eq_compares_two_state_fields():
    state = {"branch": "main", "target_branch": "main"}
    assert evaluate_condition({"field": "branch", "op": "eq", "other_field": "target_branch"}, state) is True


def test_eq_is_false_when_the_two_fields_differ():
    state = {"branch": "feat/x", "target_branch": "main"}
    assert evaluate_condition({"field": "branch", "op": "eq", "other_field": "target_branch"}, state) is False


def test_gt_compares_numerically_across_fields():
    state = {"attempt": 3, "max_attempts": 2}
    assert evaluate_condition({"field": "attempt", "op": "gt", "other_field": "max_attempts"}, state) is True


def test_absent_other_field_is_not_silently_equal_to_absent_field():
    """Two missing fields both read as None. Reporting eq=True there would make
    a typo'd field name route as 'they match' -- a fake success at a branch."""
    state = {}
    with pytest.raises(ValueError, match="other_field 'nope', which is not present"):
        evaluate_condition({"field": "gone", "op": "eq", "other_field": "nope"}, state)


def test_value_and_other_field_together_are_rejected():
    state = {"a": 1, "b": 1}
    with pytest.raises(ValueError, match="mutually exclusive"):
        evaluate_condition({"field": "a", "op": "eq", "value": 1, "other_field": "b"}, state)
