"""A source file no tool could measure is a machinery failure, not a pass.

Once the source set is filtered (factory.source_languages), every skip names a
real .py/.ts/.cs file the gate could not judge. Before this, such a file sat
outside `passed` as a recorded skip, so code nobody measured still passed.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from factory.nodes.check_code_quality import check_code_quality_node
from factory.nodes.quality_results import QualityResults, SkippedFile, skip_record
from factory.nodes.quality_tools import FileNotMeasured
from factory.state import FactoryState


def _state(workspace: str, **kw) -> FactoryState:
    return FactoryState(task="t", repo="o/r", workspace=workspace, branch="b", blueprint="x", **kw)


def test_a_python_file_multimetric_cannot_measure_is_could_not_run(tmp_path, monkeypatch):
    src = tmp_path / "service.py"
    src.write_text("def add(a, b):\n    return a + b\n")

    def multimetric_broken(_path):
        raise FileNotMeasured("multimetric", "exit 1: pygments missing")

    monkeypatch.setattr("factory.nodes.quality_analysis.get_maintainability_index", multimetric_broken)
    with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[str(src)]):
        out = check_code_quality_node(_state(str(tmp_path)))

    assert "service.py" in out["error"]
    assert "multimetric" in out["error"]
    assert (out["quality_passed"], out["check_outcome"]) == (False, "could_not_run")


@pytest.mark.parametrize("source", ["/workspace/app/page.ts", "/workspace/Program.cs"])
def test_an_unmeasured_source_file_from_the_sandbox_is_could_not_run(source):
    skipped = [SkippedFile.of(source, "lizard", "UnicodeDecodeError: bad byte")]
    results = QualityResults(passed=True, violations=[], summary="1 file(s) not fully measured",
                             files_analyzed=1, **skip_record(skipped))
    with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[source]), \
         patch("factory.nodes.check_code_quality._run_analysis", return_value=results):
        out = check_code_quality_node(_state("/tmp/ws", container_id="c1"))

    assert out["check_outcome"] == "could_not_run"
    assert source in out["error"]


def test_violations_with_every_file_measured_still_go_to_the_coder(tmp_path):
    src = tmp_path / "complex.py"
    branches = "\n".join(f"    elif x == {i}: return {i}" for i in range(1, 20))
    src.write_text(f"def f(x):\n    if x == 0:\n        return 0\n{branches}\n    else:\n        return -1\n")
    with patch("factory.nodes.check_code_quality._get_changed_files", return_value=[str(src)]):
        out = check_code_quality_node(_state(str(tmp_path)))

    assert out["quality_passed"] is False
    assert out["quality_feedback"]["violations"]
    assert out.get("gate_infra_failure") is None
