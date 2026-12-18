"""Tests for the quality analysis engine."""

from __future__ import annotations

import textwrap
import tempfile
import os

from factory.nodes.quality_analysis import (
    QualityViolation,
    QualityResults,
    analyze_file_complexity,
    analyze_files,
    DEFAULT_THRESHOLDS,
)


def _write_temp_file(content: str, suffix: str = ".py") -> str:
    """Write content to a temp file and return the path."""
    f = tempfile.NamedTemporaryFile(mode="w", suffix=suffix, delete=False)
    f.write(textwrap.dedent(content))
    f.close()
    return f.name


def test_simple_function_passes():
    path = _write_temp_file("""
        def add(a, b):
            return a + b
    """)
    try:
        results = analyze_files([path], DEFAULT_THRESHOLDS)
        assert results.passed
        assert len(results.violations) == 0
    finally:
        os.unlink(path)


def test_complex_function_fails():
    # Generate a function with high cyclomatic complexity (many if/elif branches)
    branches = "\n".join(f"    elif x == {i}: return {i}" for i in range(1, 20))
    code = f"""
def complex_func(x):
    if x == 0:
        return 0
{branches}
    else:
        return -1
"""
    path = _write_temp_file(code)
    try:
        results = analyze_files([path], DEFAULT_THRESHOLDS)
        assert not results.passed
        assert any(v.metric == "cyclomatic_complexity" for v in results.violations)
    finally:
        os.unlink(path)


def test_long_function_fails():
    # Generate a function with many lines
    lines = "\n".join(f"    x = {i}" for i in range(60))
    code = f"""
def long_func():
{lines}
    return x
"""
    path = _write_temp_file(code)
    try:
        results = analyze_files([path], {"max_function_length": 50, "cyclomatic_complexity": 15, "maintainability_index": 20, "max_file_length": 200})
        assert not results.passed
        assert any(v.metric == "max_function_length" for v in results.violations)
    finally:
        os.unlink(path)


def test_violation_has_suggestion():
    branches = "\n".join(f"    elif x == {i}: return {i}" for i in range(1, 20))
    code = f"""
def complex_func(x):
    if x == 0:
        return 0
{branches}
    else:
        return -1
"""
    path = _write_temp_file(code)
    try:
        results = analyze_files([path], DEFAULT_THRESHOLDS)
        for v in results.violations:
            assert v.suggestion, f"Violation {v.metric} missing suggestion"
    finally:
        os.unlink(path)


def test_empty_file_list_passes():
    results = analyze_files([], DEFAULT_THRESHOLDS)
    assert results.passed
    assert len(results.violations) == 0


# ── A missing analyser is an explicit error, never "no violations" ───────────

import shutil  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

from factory.nodes import quality_tools  # noqa: E402
from factory.nodes.quality_tools import AnalyzerUnavailable  # noqa: E402

_COMPLEX_SOURCE = "def f(x):\n" + "".join(f"    if x == {i}:\n        return {i}\n" for i in range(30))


def test_missing_lizard_raises_naming_the_tool(monkeypatch):
    path = _write_temp_file(_COMPLEX_SOURCE)
    monkeypatch.setitem(sys.modules, "lizard", None)  # import lizard -> ImportError
    try:
        with pytest.raises(AnalyzerUnavailable, match="lizard"):
            analyze_files([path], DEFAULT_THRESHOLDS)
    finally:
        os.unlink(path)


def test_missing_multimetric_raises_naming_the_tool(monkeypatch):
    path = _write_temp_file("def add(a, b):\n    return a + b\n")
    real_which = shutil.which
    monkeypatch.setattr(quality_tools.shutil, "which",
                        lambda name, *a, **k: None if name == "multimetric" else real_which(name, *a, **k))
    try:
        with pytest.raises(AnalyzerUnavailable, match="multimetric"):
            analyze_files([path], DEFAULT_THRESHOLDS)
    finally:
        os.unlink(path)


def test_multimetric_is_found_beside_the_interpreter_when_path_lacks_it(monkeypatch, tmp_path):
    # CI runs .venv/bin/python without activating the venv, so the console script's
    # directory is not on PATH even though the package is installed.
    script = tmp_path / "multimetric"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    monkeypatch.setenv("PATH", "/nonexistent")
    assert quality_tools._multimetric_executable() == str(script)


def test_no_files_needs_no_analyser(monkeypatch):
    monkeypatch.setitem(sys.modules, "lizard", None)
    assert analyze_files([], DEFAULT_THRESHOLDS).passed
