"""The floor parser must fail loudly on every shape of nothing-happened.

Violation prevented: Silent Fallback. `pytest` and `dotnet test` both exit 0
on a zero-collection run, so exit code alone cannot distinguish "1400 tests
passed" from "a conftest skipif turned the whole suite off". A parser that
cannot read its subject must fail, never print OK.
"""
import pytest

from scripts.gates.assert_suite_floor import (
    _PYTEST_COUNT,
    _DOTNET_LINE,
    SummaryUnparseable,
    meets_floor,
    parse_summary,
)

PYTEST_GREEN = "1433 passed, 1 skipped, 40 deselected, 8 warnings in 96.55s (0:01:36)"
PYTEST_ALL_SKIPPED = "1433 skipped in 4.10s"
PYTEST_NOTHING = "no tests ran in 0.01s"
PYTEST_FAILING = "3 failed, 1448 passed, 1 skipped, 6 warnings in 342.03s (0:05:42)"
DOTNET_GREEN = "Passed!  - Failed:     0, Passed:   813, Skipped:    46, Total:   859, Duration: 2 s"
DOTNET_EMPTY = "Passed!  - Failed:     0, Passed:     0, Skipped:   811, Total:   811, Duration: 1 s"

# orchestrator-unit.sh runs Unit then Characterization as two separate dotnet
# test invocations against ONE teed log — the real shape parse_summary must
# combine, not just read the first of.
DOTNET_UNIT_LINE = (
    "Passed!  - Failed:     0, Passed:   813, Skipped:    46, Total:   859, "
    "Duration: 2 s - FactoryOrchestrator.Tests.Unit.dll (net9.0)"
)
DOTNET_CHARACTERIZATION_LINE = (
    "Passed!  - Failed:     0, Passed:    27, Skipped:     0, Total:    27, "
    "Duration: 1 s - FactoryOrchestrator.Tests.Characterization.dll (net9.0)"
)
DOTNET_TWO_ASSEMBLIES = f"{DOTNET_UNIT_LINE}\n{DOTNET_CHARACTERIZATION_LINE}"


def test_parses_pytest_green():
    assert parse_summary(PYTEST_GREEN) == {"passed": 1433, "failed": 0, "skipped": 1}


def test_parses_pytest_failures():
    assert parse_summary(PYTEST_FAILING) == {"passed": 1448, "failed": 3, "skipped": 1}


def test_parses_dotnet_green():
    assert parse_summary(DOTNET_GREEN) == {"passed": 813, "failed": 0, "skipped": 46}


def test_all_skipped_parses_as_zero_passed():
    assert parse_summary(PYTEST_ALL_SKIPPED)["passed"] == 0


def test_no_tests_ran_is_unparseable_not_zero():
    """`no tests ran` carries no counts at all. Returning zeros would be an
    invented reading; the caller must be told the log could not be read."""
    with pytest.raises(SummaryUnparseable):
        parse_summary(PYTEST_NOTHING)


def test_unrelated_text_is_unparseable():
    with pytest.raises(SummaryUnparseable):
        parse_summary("Traceback (most recent call last):")


def test_floor_rejects_zero_passed():
    ok, reason = meets_floor({"passed": 0, "failed": 0, "skipped": 1433},
                             {"min_passed": 1300, "max_skipped": 2})
    assert not ok
    assert "passed" in reason


def test_floor_rejects_excess_skips():
    ok, reason = meets_floor({"passed": 1400, "failed": 0, "skipped": 50},
                             {"min_passed": 1300, "max_skipped": 2})
    assert not ok
    assert "skipped" in reason


def test_floor_rejects_any_failure():
    ok, _ = meets_floor({"passed": 1448, "failed": 3, "skipped": 1},
                        {"min_passed": 1300, "max_skipped": 2})
    assert not ok


def test_floor_accepts_healthy_run():
    ok, reason = meets_floor({"passed": 1433, "failed": 0, "skipped": 1},
                             {"min_passed": 1300, "max_skipped": 2})
    assert ok, reason


def test_dotnet_all_skipped_fails_floor():
    ok, _ = meets_floor(parse_summary(DOTNET_EMPTY), {"min_passed": 700, "max_skipped": 60})
    assert not ok


def test_parses_combined_totals_across_multiple_dotnet_assemblies():
    """orchestrator-unit.sh's real shape: Unit (813/0/46) + Characterization
    (27/0/0) in one log. The floor must see the SUM, 840 passed / 46 skipped,
    not just the first assembly."""
    assert parse_summary(DOTNET_TWO_ASSEMBLIES) == {"passed": 840, "failed": 0, "skipped": 46}


def test_multi_assembly_sum_is_not_just_the_first_match():
    """Regression guard for the pre-fix implementation, which read only
    `_DOTNET_LINE.search(text)` — the FIRST match — and silently dropped
    every assembly after it. Prove that shape would have under-reported."""
    first_match_only = {
        key: int(value)
        for key, value in _DOTNET_LINE.search(DOTNET_TWO_ASSEMBLIES).groupdict().items()
    }
    assert first_match_only == {"passed": 813, "failed": 0, "skipped": 46}

    combined = parse_summary(DOTNET_TWO_ASSEMBLIES)
    assert combined == {"passed": 840, "failed": 0, "skipped": 46}
    assert combined != first_match_only, (
        "parse_summary must not silently collapse to the first assembly's counts"
    )


def test_pytest_summary_anchored_to_final_line_not_earlier_lookalike():
    """A summary-shaped substring earlier in the log (here, a per-test
    SKIPPED reason mentioning '5 skipped') must not leak into the real
    totals. Only the last non-blank line — pytest's actual summary line —
    is authoritative."""
    text = (
        "collected 1440 items\n"
        "tests/test_flaky.py::test_thing SKIPPED (5 skipped fixtures upstream)\n"
        "1433 passed, 40 deselected, 8 warnings in 96.55s (0:01:36)"
    )
    assert parse_summary(text) == {"passed": 1433, "failed": 0, "skipped": 0}


def test_final_line_anchoring_differs_from_whole_log_scan():
    """Regression guard for the pre-fix implementation, which ran
    `_PYTEST_COUNT.findall()` over the ENTIRE log. Prove that shape would
    have let the earlier line's stray '5 skipped' leak into a real summary
    line that never mentions skips at all."""
    text = (
        "collected 1440 items\n"
        "tests/test_flaky.py::test_thing SKIPPED (5 skipped fixtures upstream)\n"
        "1433 passed, 40 deselected, 8 warnings in 96.55s (0:01:36)"
    )
    whole_log_scan = {"passed": 0, "failed": 0, "skipped": 0}
    for number, label in _PYTEST_COUNT.findall(text):
        whole_log_scan[label] = int(number)
    assert whole_log_scan == {"passed": 1433, "failed": 0, "skipped": 5}

    anchored = parse_summary(text)
    assert anchored == {"passed": 1433, "failed": 0, "skipped": 0}
    assert anchored != whole_log_scan
