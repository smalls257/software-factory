import pytest

from scripts.gates.repeat_invariants_check import (
    ExpectedRepeat,
    RepeatRunFacts,
    check_repeat_invariants,
)


def _facts(**overrides) -> RepeatRunFacts:
    base = dict(
        run_id="r1",
        cycles_completed=3,
        termination_reason="max_cycles_reached",
        node_sequence=["coder", "pr"] * 3,
        carry_keys=["branch"],
        dropped_events=0,
    )
    return RepeatRunFacts(**{**base, **overrides})


def _expected(**overrides) -> ExpectedRepeat:
    base = dict(
        cycles=3,
        termination_reason="max_cycles_reached",
        cycle_sequence=["coder", "pr"],
        declared_outputs=["branch"],
    )
    return ExpectedRepeat(**{**base, **overrides})


def test_a_matching_run_reports_no_divergences():
    assert check_repeat_invariants(_facts(), _expected()) == []


def test_a_wrong_cycle_count_diverges():
    divergences = check_repeat_invariants(_facts(cycles_completed=2), _expected())

    assert any("cycles_completed" in d for d in divergences)


def test_a_budget_stop_reported_as_a_convergence_stop_diverges():
    """The two outcomes have the same cycle count and different meanings —
    the whole reason termination_reason is persisted separately."""
    divergences = check_repeat_invariants(
        _facts(termination_reason="converged:open_findings"), _expected())

    assert any("termination_reason" in d for d in divergences)


def test_a_node_sequence_that_is_not_n_repetitions_diverges():
    divergences = check_repeat_invariants(
        _facts(node_sequence=["coder", "pr", "coder"]), _expected())

    assert any("node_sequence" in d for d in divergences)


def test_an_undeclared_field_in_the_carry_diverges():
    """The gate's first live demonstration: a run whose carry leaked an
    undeclared field must go red."""
    divergences = check_repeat_invariants(
        _facts(carry_keys=["branch", "repo"]), _expected())

    assert any("carry" in d and "repo" in d for d in divergences)


def test_dropped_events_are_reported():
    divergences = check_repeat_invariants(_facts(dropped_events=4), _expected())

    assert any("dropped_events" in d for d in divergences)


def test_a_run_with_no_cycle_count_is_not_a_valid_subject():
    """NULL means "not measured" (migration 43). Reading it as 0 would let an
    unmeasured run pass a zero-cycle expectation."""
    with pytest.raises(ValueError):
        check_repeat_invariants(_facts(cycles_completed=None), _expected())


def test_parse_argv_requires_observed_carry_keys_separately_from_declared():
    """The defect this pins: the CLI used to pass `declared_outputs` in as the
    OBSERVED carry keys, so the carry invariant compared a set against itself
    and could never fail from the command line. Observed carry is its own
    argument, sourced from the run, so the check has two independent sides.
    """
    from scripts.gates.repeat_invariants_check import parse_argv

    parsed = parse_argv([
        "gate", "r1", "3", "max_cycles_reached", "coder,pr", "branch,stowaway", "branch",
    ])

    assert not isinstance(parsed, str)
    run_id, expected, observed_carry = parsed
    assert run_id == "r1"
    assert expected.declared_outputs == ["branch"]
    assert observed_carry == ["branch", "stowaway"]
    assert observed_carry != expected.declared_outputs


def test_parse_argv_rejects_a_missing_observed_carry_argument():
    from scripts.gates.repeat_invariants_check import parse_argv

    parsed = parse_argv(["gate", "r1", "3", "max_cycles_reached", "coder,pr"])

    assert isinstance(parsed, str)
    assert "observed_carry_keys_csv" in parsed


def test_parse_argv_rejects_a_run_with_no_declared_outputs():
    from scripts.gates.repeat_invariants_check import parse_argv

    parsed = parse_argv(["gate", "r1", "3", "max_cycles_reached", "coder,pr", "branch"])

    assert isinstance(parsed, str)
    assert "declared output" in parsed


def test_parse_argv_rejects_a_non_numeric_cycle_count():
    from scripts.gates.repeat_invariants_check import parse_argv

    parsed = parse_argv(["gate", "r1", "three", "max_cycles_reached", "coder,pr", "branch", "branch"])

    assert isinstance(parsed, str)
    assert "expected_cycles" in parsed


def test_parse_argv_treats_an_empty_observed_carry_as_no_keys_not_one_blank():
    from scripts.gates.repeat_invariants_check import parse_argv

    parsed = parse_argv(["gate", "r1", "0", "max_cycles_reached", "coder", "", "branch"])

    assert not isinstance(parsed, str)
    assert parsed[2] == []
