import pytest

from factory_sdk.dsl.loop import loop, when, when_field


def test_emits_the_shape_the_evaluator_reads():
    assert when_field("branch", "eq", "target_branch").to_dict() == {
        "op": "eq", "field": "branch", "other_field": "target_branch",
    }


def test_rejects_an_operator_the_runtime_cannot_execute():
    with pytest.raises(ValueError, match="unsupported operator"):
        when_field("branch", "matches", "target_branch")


def test_rejects_valueless_operators():
    """is_null takes no right-hand side at all, so a two-field form of it is
    incoherent -- caught at authoring time, not as a dead edge in a live run."""
    with pytest.raises(
        ValueError,
        match=r"does not take a right-hand side — use when\('branch', 'is_null'\)",
    ):
        when_field("branch", "is_null", "target_branch")


def test_rejects_a_blank_other_field():
    with pytest.raises(ValueError, match="other_field"):
        when_field("branch", "eq", "")


def test_reachable_as_a_loop_attribute_like_when():
    """`when` is reachable both as a module-level import and as `loop.when` —
    an author who has learned the `loop.when(...)` idiom should find
    `loop.when_field(...)` the same way. Asserting identity (not just
    presence) fails loudly if the attribute assignment at the bottom of
    loop.py is ever dropped again, rather than silently drifting into an
    AttributeError only a real caller would discover.
    """
    assert loop.when is when
    assert loop.when_field is when_field
