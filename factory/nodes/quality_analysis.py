"""Quality analysis engine: turns per-file metrics into threshold violations.

Analyzes changed files for cyclomatic complexity, function length, file
length and maintainability. The measuring tools (Lizard, Multimetric) live
behind factory.nodes.quality_tools.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from factory.nodes.quality_results import QualityResults, QualityViolation, SkippedFile, skip_record
from factory.nodes.quality_tools import (
    FileNotMeasured,
    analyze_file_complexity,
    get_maintainability_index,
    require_analyzers,
)

logger = logging.getLogger(__name__)

DEFAULT_THRESHOLDS = {
    "cyclomatic_complexity": 15,
    "maintainability_index": 20,
    "max_function_length": 50,
    "max_file_length": 200,
}


SUGGESTIONS = {
    "cyclomatic_complexity": "Extract conditional branches into named helper functions",
    "max_function_length": "Split into smaller functions with clear single responsibilities",
    "max_file_length": "Decompose into focused modules with well-defined interfaces",
    "maintainability_index": "Reduce complexity and improve code structure",
}


def analyze_files(
    file_paths: list[str],
    thresholds: dict[str, float],
) -> QualityResults:
    """Analyze a list of files against quality thresholds.

    Raises AnalyzerUnavailable, naming the tool, when an analyser is missing.
    """
    if not file_paths:
        return QualityResults(
            passed=True, violations=[], summary="No files to analyze",
            files_analyzed=0,
        )
    require_analyzers()

    violations: list[QualityViolation] = []
    all_complexities: list[float] = []
    mi_values: list[float] = []
    skipped: list[SkippedFile] = []

    cc_threshold = thresholds.get("cyclomatic_complexity", 15)
    fn_len_threshold = thresholds.get("max_function_length", 50)
    file_len_threshold = thresholds.get("max_file_length", 200)
    mi_threshold = thresholds.get("maintainability_index", 20)

    for file_path in file_paths:
        _measure(file_path, skipped, lambda: _collect_function_violations(
            file_path, cc_threshold, fn_len_threshold, violations, all_complexities))
        _measure(file_path, skipped, lambda: _collect_file_length_violation(
            file_path, file_len_threshold, violations))
        _measure(file_path, skipped, lambda: _collect_mi_violation(
            file_path, mi_threshold, violations, mi_values))

    return QualityResults(
        passed=not violations,
        violations=violations,
        summary=_summary(len(file_paths), len(violations), skipped),
        avg_complexity=sum(all_complexities) / len(all_complexities) if all_complexities else 0.0,
        max_complexity=max(all_complexities, default=0.0),
        maintainability_index=sum(mi_values) / len(mi_values) if mi_values else 100.0,
        files_analyzed=len(file_paths),
        **skip_record(skipped),
    )


def _measure(file_path: str, skipped: list[SkippedFile], collect: Callable[[], None]) -> None:
    try:
        collect()
    except FileNotMeasured as exc:
        logger.warning("quality tool could not measure file",
                       extra={"file": file_path, "tool": exc.tool, "reason": exc.reason})
        skipped.append(SkippedFile.of(file_path, exc.tool, exc.reason))


def _summary(file_count: int, violation_count: int, skipped: list[SkippedFile]) -> str:
    verdict = (f"{file_count} files analyzed, {violation_count} violations" if violation_count
               else f"All {file_count} files meet quality standards")
    if not skipped:
        return verdict
    unmeasured = len({skip.file for skip in skipped})
    omitted = skip_record(skipped)["skipped_files_omitted"]
    listing = f" ({omitted} more skip(s) not listed)" if omitted else ""
    return f"{verdict}; {unmeasured} file(s) not fully measured{listing}"


def _collect_function_violations(
    file_path: str,
    cc_threshold: float,
    fn_len_threshold: float,
    violations: list[QualityViolation],
    all_complexities: list[float],
) -> None:
    """Append per-function complexity and length violations for one file."""
    functions = analyze_file_complexity(file_path)
    for fn in functions:
        cc = fn["complexity"]
        all_complexities.append(cc)

        if cc > cc_threshold:
            violations.append(QualityViolation(
                file=fn["file"], function=fn["function"],
                metric="cyclomatic_complexity",
                value=cc, threshold=cc_threshold,
                suggestion=SUGGESTIONS["cyclomatic_complexity"],
            ))

        if fn["length"] > fn_len_threshold:
            violations.append(QualityViolation(
                file=fn["file"], function=fn["function"],
                metric="max_function_length",
                value=fn["length"], threshold=fn_len_threshold,
                suggestion=SUGGESTIONS["max_function_length"],
            ))


def _collect_file_length_violation(
    file_path: str,
    file_len_threshold: float,
    violations: list[QualityViolation],
) -> None:
    """Append a file-length violation if the file exceeds the threshold."""
    try:
        # Binary mode: counting lines needs no decoding, so any encoding counts.
        with open(file_path, "rb") as f:
            line_count = sum(1 for _ in f)
    except OSError as exc:
        raise FileNotMeasured("line-count", f"{type(exc).__name__}: {exc}") from exc
    if line_count > file_len_threshold:
        violations.append(QualityViolation(
            file=file_path, function=None,
            metric="max_file_length",
            value=line_count, threshold=file_len_threshold,
            suggestion=SUGGESTIONS["max_file_length"],
        ))


def _collect_mi_violation(
    file_path: str,
    mi_threshold: float,
    violations: list[QualityViolation],
    mi_values: list[float],
) -> None:
    """Append a maintainability-index violation if MI falls below the threshold."""
    mi = get_maintainability_index(file_path)
    mi_values.append(mi)
    if mi < mi_threshold:
        violations.append(QualityViolation(
            file=file_path, function=None,
            metric="maintainability_index",
            value=mi, threshold=mi_threshold,
            suggestion=SUGGESTIONS["maintainability_index"],
        ))
