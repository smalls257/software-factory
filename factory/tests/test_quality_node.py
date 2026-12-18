"""Tests for the quality pipeline node."""

from __future__ import annotations

import tempfile
import textwrap
import os
from unittest.mock import MagicMock, patch

from factory.nodes.check_code_quality import check_code_quality_node
from factory.state import FactoryState


def _make_state(workspace: str, **overrides) -> FactoryState:
    defaults = {
        "task": "test",
        "repo": "org/repo",
        "workspace": workspace,
        "branch": "feature",
        "blueprint": "test",
    }
    defaults.update(overrides)
    return FactoryState(**defaults)


def test_quality_passes_clean_code():
    with tempfile.TemporaryDirectory() as ws:
        # Write a clean Python file
        src = os.path.join(ws, "clean.py")
        with open(src, "w") as f:
            f.write("def add(a, b):\n    return a + b\n")

        state = _make_state(ws)
        with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[src]):
            patch_dict = check_code_quality_node(state)

        assert patch_dict["quality_passed"] is True
        assert patch_dict.get("error") is None


def test_quality_fails_complex_code():
    with tempfile.TemporaryDirectory() as ws:
        branches = "\n".join(f"    elif x == {i}: return {i}" for i in range(1, 20))
        src = os.path.join(ws, "complex.py")
        with open(src, "w") as f:
            f.write(f"def complex_func(x):\n    if x == 0:\n        return 0\n{branches}\n    else:\n        return -1\n")

        state = _make_state(ws)
        with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[src]):
            patch_dict = check_code_quality_node(state)

        assert patch_dict["quality_passed"] is False
        assert patch_dict["quality_feedback"] is not None
        assert patch_dict["quality_attempt"] == 1


def test_quality_increments_attempt():
    with tempfile.TemporaryDirectory() as ws:
        branches = "\n".join(f"    elif x == {i}: return {i}" for i in range(1, 20))
        src = os.path.join(ws, "complex.py")
        with open(src, "w") as f:
            f.write(f"def complex_func(x):\n    if x == 0:\n        return 0\n{branches}\n    else:\n        return -1\n")

        state = _make_state(ws, quality_attempt=1)
        with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[src]):
            patch_dict = check_code_quality_node(state)

        assert patch_dict["quality_attempt"] == 2


def test_quality_empty_diff_is_could_not_run_not_a_pass():
    with tempfile.TemporaryDirectory() as ws:
        state = _make_state(ws)
        with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[]):
            patch_dict = check_code_quality_node(state)

        assert patch_dict["quality_passed"] is False
        assert patch_dict["check_outcome"] == "could_not_run"


def test_missing_analyser_is_could_not_run_naming_the_tool_not_a_pass(monkeypatch):
    """A missing analyser must not read as clean code: the node reports
    could_not_run naming the tool, and the loop routes it."""
    import sys

    with tempfile.TemporaryDirectory() as ws:
        src = os.path.join(ws, "complex.py")
        with open(src, "w") as f:
            f.write("def f(x):\n" + "".join(f"    if x == {i}:\n        return {i}\n" for i in range(30)))
        monkeypatch.setitem(sys.modules, "lizard", None)
        with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[src]):
            out = check_code_quality_node(_make_state(ws))

    assert out["quality_passed"] is False
    assert out["check_outcome"] == "could_not_run"
    assert "lizard" in out["error"]


def _git(cwd: str, *args: str) -> None:
    import subprocess
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def test_a_failed_local_listing_is_could_not_run_not_a_pass():
    """Both git commands fail (not a repository -- or, under unix_user
    isolation, unreadable by the agent user). That used to read as 'no files
    to analyze' and pass."""
    with tempfile.TemporaryDirectory() as not_a_repo:
        out = check_code_quality_node(_make_state(not_a_repo))

    assert out["quality_passed"] is False
    assert out["check_outcome"] == "could_not_run"
    assert "could not list changed files" in out["error"]
