"""check_code_quality's three outcomes, with the analysis stubbed to real-shaped results."""

from __future__ import annotations

from unittest.mock import patch

from factory.nodes.check_code_quality import ACTION, check_code_quality_node
from factory.nodes.quality_results import QualityResults, QualityViolation, SkippedFile, skip_record
from factory.nodes.quality_tools import AnalyzerUnavailable
from factory.state import FactoryState

SOURCE = "/w/app.py"


def run_node(results=None, error=None, changed=(SOURCE,), **state):
    def analysis(*_):
        if error:
            raise error
        return results

    base = FactoryState(task="t", repo="o/r", workspace="/w", branch="b", blueprint="x", **state)
    with patch("factory.nodes.check_code_quality._get_changed_files", return_value=list(changed)), \
         patch("factory.nodes.check_code_quality._run_analysis", analysis):
        return check_code_quality_node(base)


def clean(files=1):
    return QualityResults(passed=True, violations=[], summary=f"All {files} files meet quality standards",
                          files_analyzed=files)


def too_complex():
    violation = QualityViolation(SOURCE, "f", "cyclomatic_complexity", 20, 15, "split it")
    return QualityResults(passed=False, violations=[violation], summary="1 files analyzed, 1 violations",
                          files_analyzed=1)


def test_thresholds_met_is_passed_and_writes_the_quality_fields():
    out = run_node(clean())
    assert (out["check_outcome"], out["quality_passed"], out["quality_feedback"], out["error"]) == ("passed", True, None, None)
    assert out["quality_attempt"] == 1 and out["quality_results"]["summary"].startswith("All 1 files")


def test_broken_thresholds_are_failed_and_feedback_goes_to_the_coder():
    out = run_node(too_complex(), quality_attempt=1)
    assert (out["check_outcome"], out["quality_passed"], out["quality_attempt"]) == ("failed", False, 2)
    assert out["quality_feedback"]["violations"][0]["metric"] == "cyclomatic_complexity"
    assert out["error"].startswith("check_code_quality failed:")


def test_zero_measured_files_is_could_not_run_not_a_pass():
    out = run_node(clean(files=0), changed=())
    assert (out["check_outcome"], out["quality_passed"], out["error_category"]) == ("could_not_run", False, "infra")
    assert "no source files were measured" in out["error"]


def test_an_analyzer_that_is_not_installed_is_could_not_run_without_coder_feedback():
    out = run_node(error=AnalyzerUnavailable("quality analyser not installed: lizard"))
    assert (out["check_outcome"], out["quality_feedback"]) == ("could_not_run", None)
    assert "lizard" in out["error"]


def test_a_file_one_tool_could_not_measure_is_could_not_run_even_beside_clean_files():
    skipped = [SkippedFile.of(SOURCE, "multimetric", "exit 1")]
    results = QualityResults(passed=True, violations=[], summary="x", files_analyzed=2, **skip_record(skipped))
    out = run_node(results)
    assert out["check_outcome"] == "could_not_run"
    assert "multimetric could not measure 1 source file(s)" in out["error"]


def test_the_report_has_one_step_per_analyzer():
    out = run_node(too_complex())
    steps = {step["name"]: step["outcome"] for step in out["check_report"]["steps"]}
    assert steps == {"lizard": "failed", "multimetric": "passed", "line-count": "passed"}


def test_no_outcome_carries_the_infra_failure_flag():
    for out in (run_node(clean()), run_node(too_complex()), run_node(clean(0), changed=())):
        assert "gate_infra_failure" not in out


def test_action_stays_an_evaluator_that_writes_the_quality_fields():
    assert (ACTION.name, ACTION.version, ACTION.node_type) == ("check_code_quality", 1, "evaluator")
    assert {"quality_passed", "quality_feedback", "check_outcome", "check_report"} <= set(ACTION.writes)
