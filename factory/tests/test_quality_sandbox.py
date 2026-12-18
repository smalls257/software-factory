"""The quality node's in-sandbox analysis, exercised with a stub sandbox exec
(stub over mock: it returns real-shaped CompletedProcess results). Listing
changed files is covered in test_quality_listing.py."""

from __future__ import annotations

import subprocess

from factory.nodes import quality_sandbox


def _completed(stdout: str, returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


def test_analysis_runs_on_the_interpreter_the_image_declares(monkeypatch):
    commands: list[list[str]] = []

    def stub_exec(container_id, cmd, cwd):
        commands.append(cmd)
        if cmd == ["printenv", "FACTORY_ANALYSIS_PYTHON"]:
            return _completed("/usr/bin/python3\n")
        return _completed('{"passed": true, "violations": [], "summary": "ok"}')

    monkeypatch.setattr(quality_sandbox, "exec_in_sandbox", stub_exec)

    quality_sandbox.analyze_in_container("cid", ["/workspace/repo/a.py"], {})

    assert commands[-1][:2] == ["/usr/bin/python3", "-c"]


def test_an_image_without_a_declared_interpreter_is_a_machinery_failure(monkeypatch):
    import pytest

    monkeypatch.setattr(quality_sandbox, "exec_in_sandbox", lambda *a, **k: _completed("", returncode=1))

    with pytest.raises(quality_sandbox.QualityAnalysisUnavailable, match="FACTORY_ANALYSIS_PYTHON"):
        quality_sandbox.analyze_in_container("cid", ["/workspace/repo/a.py"], {})
