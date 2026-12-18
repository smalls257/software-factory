"""Check code quality of the changed files: complexity, length and maintainability.

Violation prevented: Silent Fallback. The old node passed when the analyzer saw no
files, and escalated analyzer outages through a raised exception. Under the check
contract a run that measured nothing, or could not measure some source file, is
`could_not_run`, and only broken thresholds are `failed`.

When a sandbox container_id is present, all analysis runs inside the container
(git commands, lizard, multimetric): the worker cannot see the sandbox's repo path.
"""

from __future__ import annotations

import logging
from typing import Any

from factory.action_descriptor import ActionDescriptor
from factory.checks import CheckOutcome, CheckReport, StepResult, conclude, could_not_run, to_state_patch
from factory.checks.reporting import publish_check_verdict
from factory.nodes.quality_analysis import DEFAULT_THRESHOLDS, analyze_files
from factory.nodes.quality_listing import changed_files
from factory.nodes.quality_results import QualityResults
from factory.nodes.quality_sandbox import QualityAnalysisUnavailable, analyze_in_container
from factory.nodes.quality_tools import AnalyzerUnavailable
from factory.observability import observe_span
from factory.source_languages import SourceSelection, select_source_files
from factory.state import FactoryState

logger = logging.getLogger(__name__)
CHECK_NAME = "check_code_quality"
EXAMPLES_PER_STEP = 3
# Each analyzer owns the metrics it produces; line-count is the file-length tool's own name.
METRICS_BY_ANALYZER = {
    "lizard": ("cyclomatic_complexity", "max_function_length"),
    "multimetric": ("maintainability_index",),
    "line-count": ("max_file_length",),
}

ACTION = ActionDescriptor(
    name=CHECK_NAME,
    version=1,
    title="Check code quality",
    description=(
        "Measures the files changed by the last commit for cyclomatic complexity, function length, "
        "file length and maintainability, and reports passed, failed or could_not_run. Broken "
        "thresholds are failed; a missing or crashed analyzer, or source that could not be measured, "
        "is could_not_run. A change with no source files passes. "
        "Use when changed code needs a structure check before tests or review. "
        "Do not use as a substitute for tests or lint."
    ),
    node_type="evaluator",
    entry="check_code_quality_node",
    reads=("workspace", "container_id"),
    writes=("quality_passed", "quality_feedback", "quality_attempt", "quality_results",
            "check_outcome", "check_report", "gate_passed", "error", "error_category"),
    tags=("check", "quality"),
    gate_policy="fail_closed",
)


def check_code_quality_node(state: FactoryState) -> dict[str, Any]:
    """Analyze code quality of changed files. Returns state patch."""
    with observe_span(CHECK_NAME, "span"):
        attempt = state.get("quality_attempt", 0) + 1
        report, results = _measure_changes(state["workspace"], state.get("container_id"))
        publish_check_verdict(report)
        return {**to_state_patch(report), **_quality_fields(report, results, attempt)}


def _measure_changes(workspace: str, container_id: str | None) -> tuple[CheckReport, QualityResults | None]:
    try:
        selection = _changed_source(workspace, container_id)
        results = _run_analysis(list(selection.sources), DEFAULT_THRESHOLDS, container_id)
    except (QualityAnalysisUnavailable, AnalyzerUnavailable) as exc:
        logger.warning("Quality analyzer could not run: %s", exc)
        return could_not_run(CHECK_NAME, f"Quality analyzer could not run: {exc}"), None
    if selection.non_source and not selection.sources:
        return _nothing_to_measure(len(selection.non_source)), results
    return _report_for(results), results


def _nothing_to_measure(non_source_count: int) -> CheckReport:
    # Every changed file was listed and none is code (docs, lockfiles), so no threshold can be broken.
    # Calling this could_not_run would page a person for every documentation change.
    summary = f"no source files among {non_source_count} changed file(s), so there was nothing to measure"
    step = StepResult("scope", CheckOutcome.PASSED, ("git", "diff"), None, {"non_source": non_source_count}, summary, "")
    return conclude(CHECK_NAME, [step], {})


def _report_for(results: QualityResults) -> CheckReport:
    if results.files_analyzed == 0:
        # An empty change set proves nothing about the code, and a pass here lets unmeasured work through.
        return could_not_run(CHECK_NAME, "no source files were measured")
    return conclude(CHECK_NAME, [_analyzer_step(tool, results) for tool in METRICS_BY_ANALYZER], {})


def _analyzer_step(tool: str, results: QualityResults) -> StepResult:
    violations = [v for v in results.violations if v.metric in METRICS_BY_ANALYZER[tool]]
    unmeasured = results.skips_by_tool.get(tool, 0)
    outcome, summary = _step_verdict(tool, len(violations), unmeasured, results)
    counts = {"files": results.files_analyzed, "violations": len(violations), "unmeasured": unmeasured}
    return StepResult(tool, outcome, (tool,), None, counts, summary, "")


def _step_verdict(tool: str, violations: int, unmeasured: int, results: QualityResults) -> tuple[CheckOutcome, str]:
    # A skip is source the check could not judge: a machinery failure, never a pass.
    if unmeasured:
        skips = [s for s in results.skipped_files if s.tool == tool][:EXAMPLES_PER_STEP]
        examples = "; ".join(f"{s.file} ({s.tool}: {s.reason})" for s in skips)
        return CheckOutcome.COULD_NOT_RUN, f"{tool} could not measure {unmeasured} source file(s): {examples}"
    if violations:
        return CheckOutcome.FAILED, f"{tool} found {violations} threshold violation(s)"
    return CheckOutcome.PASSED, f"{tool} passed"


def _quality_fields(report: CheckReport, results: QualityResults | None, attempt: int) -> dict[str, Any]:
    if report.outcome is CheckOutcome.COULD_NOT_RUN or results is None:
        # No feedback: the coder cannot fix a missing analyzer, and retries would burn on it.
        return {"quality_passed": False, "quality_attempt": attempt,
                "quality_results": {"summary": report.reason}, "quality_feedback": None}
    passed = report.outcome is CheckOutcome.PASSED
    return {"quality_passed": passed, "quality_attempt": attempt,
            "quality_results": results.to_feedback(),
            "quality_feedback": None if passed else results.to_feedback()}


def _changed_source(workspace: str, container_id: str | None) -> SourceSelection:
    """Only measurable source reaches the analysers. Lockfiles, JSON and SVG are
    out of scope, not unmeasured: counting them as skips would bury a real one."""
    selection = select_source_files(_get_changed_files(workspace, container_id))
    _refuse_unmeasurable_source(selection)
    if selection.non_source:
        logger.info("quality: changed files outside the source set not measured",
                    extra={"non_source_count": len(selection.non_source),
                           "languages": sorted(selection.languages)})
    return selection


def _refuse_unmeasurable_source(selection: SourceSelection) -> None:
    """One cause for the whole change, not a skip per file: the check cannot
    judge source in a language no shipped analyser measures."""
    if not selection.unmeasurable:
        return
    languages = ", ".join(f"{language} ({', '.join(exts)})"
                          for language, exts in selection.unmeasurable_by_language().items())
    raise QualityAnalysisUnavailable(
        f"no shipped analyser measures {languages}: "
        f"{len(selection.unmeasurable)} source file(s) changed, e.g. {selection.unmeasurable[0]}")


def _get_changed_files(workspace: str, container_id: str | None) -> list[str]:
    return changed_files(workspace, container_id)


def _run_analysis(
    file_paths: list[str],
    thresholds: dict[str, float],
    container_id: str | None,
) -> QualityResults:
    if container_id:
        return analyze_in_container(container_id, file_paths, thresholds)
    return analyze_files(file_paths, thresholds)
