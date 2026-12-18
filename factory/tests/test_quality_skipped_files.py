"""A file a quality tool cannot measure is recorded in the result -- tool,
path and reason -- never dropped with only a log line. Otherwise the measured
set shrinks silently and an unparseable file reads as a clean one."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import lizard

from factory.nodes import quality_sandbox, quality_tools
from factory.nodes.quality_analysis import DEFAULT_THRESHOLDS, analyze_files
from factory.nodes.quality_results import QualityResults, SkippedFile

_REPO = Path(__file__).resolve().parents[2]


def _source(tmp_path: Path, name: str = "ok.py") -> str:
    path = tmp_path / name
    path.write_text("def add(a, b):\n    return a + b\n")
    return str(path)


def test_a_file_lizard_cannot_parse_is_recorded_not_dropped(tmp_path, monkeypatch):
    broken, fine = _source(tmp_path, "broken.py"), _source(tmp_path, "fine.py")
    real_analyze = lizard.analyze_file.analyze_source_code

    def analyze_or_fail(path, code):
        if path == broken:
            raise ValueError("unparseable token")
        return real_analyze(path, code)

    monkeypatch.setattr(lizard.analyze_file, "analyze_source_code", analyze_or_fail)

    results = analyze_files([broken, fine], DEFAULT_THRESHOLDS)

    assert results.skipped_files == [SkippedFile(broken, "lizard", "ValueError: unparseable token")]
    assert results.files_skipped == 1
    assert "1 file(s) not fully measured" in results.summary
    feedback = results.to_feedback()
    assert feedback["files_skipped"] == 1
    assert feedback["skipped_files"] == [{"file": broken, "tool": "lizard", "reason": "ValueError: unparseable token"}]


def test_a_multimetric_failure_is_recorded_with_its_exit_and_stderr(tmp_path, monkeypatch):
    path = _source(tmp_path)
    failed = subprocess.CompletedProcess(args=[], returncode=2, stdout="", stderr="no lexer for file")
    monkeypatch.setattr(quality_tools.subprocess, "run", lambda *a, **k: failed)

    results = analyze_files([path], DEFAULT_THRESHOLDS)

    assert results.skipped_files == [SkippedFile(path, "multimetric", "exit 2: no lexer for file")]


def test_an_unreadable_file_is_recorded_by_every_tool_that_missed_it(tmp_path):
    missing = str(tmp_path / "gone.py")

    results = analyze_files([missing], DEFAULT_THRESHOLDS)

    assert {skip.tool for skip in results.skipped_files} == {"lizard", "line-count", "multimetric"}
    assert results.files_skipped == 1


def test_a_non_utf8_file_is_measured_not_skipped(tmp_path):
    # Skips must be real: a readable file in another encoding is still measured.
    latin1 = tmp_path / "latin1.py"
    latin1.write_bytes("def f():\n    return '\xe9'\n".encode("latin-1"))

    results = analyze_files([str(latin1)], DEFAULT_THRESHOLDS)

    assert results.skipped_files == []


def test_a_fully_measured_run_reports_no_skips(tmp_path):
    results = analyze_files([_source(tmp_path)], DEFAULT_THRESHOLDS)

    assert results.skipped_files == [] and results.files_skipped == 0
    assert results.to_feedback()["skipped_files"] == []


def test_skips_survive_the_sandbox_script_round_trip(tmp_path, monkeypatch):
    """Run the real in-sandbox script, then parse its stdout the way the node
    does: a field the script forgets to serialise would vanish here."""
    missing = str(tmp_path / "gone.py")
    env = {**os.environ, "PYTHONPATH": str(_REPO),
           "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    script = subprocess.run(
        [sys.executable, "-c", quality_sandbox._ANALYSIS_SCRIPT, json.dumps([missing]),
         json.dumps(DEFAULT_THRESHOLDS)], capture_output=True, text=True, env=env, timeout=120)
    assert script.returncode == 0, script.stderr
    monkeypatch.setattr(quality_sandbox, "exec_in_sandbox", lambda *a, **k: script)

    parsed = quality_sandbox.analyze_in_container("cid", [missing], DEFAULT_THRESHOLDS)

    assert parsed == analyze_files([missing], DEFAULT_THRESHOLDS)
    assert parsed.files_skipped == 1


def test_results_round_trip_through_their_dict_form():
    from factory.nodes.quality_results import skip_record
    results = QualityResults(passed=True, violations=[], summary="s",
                             **skip_record([SkippedFile("a.py", "lizard", "boom")]))
    assert QualityResults.from_dict(json.loads(json.dumps(asdict(results)))) == results


def test_a_mass_skip_is_capped_but_counted_exactly():
    """A repo-wide parser failure must not bloat workflow state or span
    metadata: keep the first entries, but the counts stay exact."""
    from factory.nodes.quality_results import MAX_RECORDED_SKIPS, skip_record

    skips = ([SkippedFile(f"f{i}.py", "lizard", "boom") for i in range(120)]
             + [SkippedFile(f"f{i}.py", "multimetric", "boom") for i in range(30)])

    record = skip_record(skips)

    assert len(record["skipped_files"]) == MAX_RECORDED_SKIPS == 50
    assert record["skipped_files"] == skips[:50]
    assert record["files_skipped"] == 120
    assert record["skips_by_tool"] == {"lizard": 120, "multimetric": 30}
    assert record["skipped_files_omitted"] == 100


def test_an_uncapped_record_omits_nothing():
    from factory.nodes.quality_results import skip_record

    assert skip_record([SkippedFile("a.py", "lizard", "boom")])["skipped_files_omitted"] == 0


def test_a_long_reason_is_truncated_and_marked():
    from factory.nodes.quality_results import MAX_REASON_CHARS

    skip = SkippedFile.of("a.py", "multimetric", "x" * 5000)

    assert len(skip.reason) <= MAX_REASON_CHARS
    assert skip.reason.endswith("…[truncated]")


def test_analyze_files_reports_exact_counts_beyond_the_cap(tmp_path, monkeypatch):
    missing = [str(tmp_path / f"gone{i}.py") for i in range(60)]
    no_such_file = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="No such file")
    monkeypatch.setattr(quality_tools.subprocess, "run", lambda *a, **k: no_such_file)

    results = analyze_files(missing, DEFAULT_THRESHOLDS)

    assert results.files_skipped == 60
    assert len(results.skipped_files) == 50
    assert results.skips_by_tool == {"lizard": 60, "line-count": 60, "multimetric": 60}
    assert "60 file(s) not fully measured" in results.summary
    assert "130 more skip(s) not listed" in results.summary
    assert results.skipped_files_omitted == 130
    feedback = results.to_feedback()
    assert feedback["skips_by_tool"] == results.skips_by_tool
    assert feedback["skipped_files_omitted"] == 130
