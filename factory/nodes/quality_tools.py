"""The quality node's measuring tools: Lizard (per-function complexity and
length) and the Multimetric CLI (maintainability index), plus the check that
both are installed before a verdict is attempted."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys


class AnalyzerUnavailable(Exception):
    """A quality analyser is not installed, so no verdict is possible.

    Distinct from "no violations": before this existed a missing lizard read
    as zero functions and a missing multimetric as no MI data, so the gate
    passed code it never measured.
    """


class FileNotMeasured(Exception):
    """One tool could not measure one file; the caller records it as skipped."""

    def __init__(self, tool: str, reason: str) -> None:
        super().__init__(f"{tool}: {reason}")
        self.tool = tool
        self.reason = reason


def require_analyzers() -> None:
    missing = [tool for tool, present in (
        ("lizard", _module_installed("lizard")),
        ("multimetric", _multimetric_executable() is not None),
    ) if not present]
    if missing:
        raise AnalyzerUnavailable(f"quality analyser not installed: {', '.join(missing)}")


def _multimetric_executable() -> str | None:
    """Locate the multimetric console script that was installed with this interpreter.

    pip puts it beside the interpreter, and an unactivated venv (CI runs
    .venv/bin/python without activating it) keeps that directory off PATH. A bare
    "multimetric" then raised FileNotFoundError, or found a different install."""
    beside_interpreter = shutil.which("multimetric", path=os.path.dirname(sys.executable))
    return beside_interpreter or shutil.which("multimetric")


def _module_installed(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ValueError:  # sys.modules[name] is None: the import is blocked
        return False


def analyze_file_complexity(file_path: str) -> list[dict]:
    """Per-function metrics from Lizard. Raises FileNotMeasured if it cannot parse the file."""
    import lizard  # a missing install must surface, not read as "no functions"
    try:
        # Read via auto_read, not lizard.analyze_file: the latter swallows read
        # and decode errors and returns an empty result, i.e. "no functions".
        analysis = lizard.analyze_file.analyze_source_code(file_path, lizard.auto_read(file_path))
    except Exception as exc:
        raise FileNotMeasured("lizard", f"{type(exc).__name__}: {exc}") from exc
    return [
        {"function": fn.name, "complexity": fn.cyclomatic_complexity,
         "length": fn.nloc, "file": file_path}
        for fn in analysis.function_list
    ]


def get_maintainability_index(file_path: str) -> float:
    """Maintainability index (0-100) from the multimetric CLI. Raises FileNotMeasured
    when it fails, times out, or reports no index for the file."""
    executable = _multimetric_executable()
    if executable is None:
        raise AnalyzerUnavailable("quality analyser not installed: multimetric")
    try:
        result = subprocess.run([executable, file_path], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise FileNotMeasured("multimetric", "timed out after 30s") from exc
    if result.returncode != 0:
        raise FileNotMeasured("multimetric", f"exit {result.returncode}: {result.stderr.strip()[:300]}")
    return _maintainability_index_from(result.stdout)


def _maintainability_index_from(stdout: str) -> float:
    # multimetric prints {"files": {path: {"maintainability_index": N, ...}}, ...}
    try:
        files = json.loads(stdout).get("files", {})
    except json.JSONDecodeError as exc:
        raise FileNotMeasured("multimetric", f"unparseable output: {exc}") from exc
    for metrics in files.values():
        if metrics.get("maintainability_index") is not None:
            return float(metrics["maintainability_index"])
    raise FileNotMeasured("multimetric", "no maintainability_index in output")
