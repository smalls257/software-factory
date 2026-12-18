"""Run check_dotnet for real against the fixture projects. Needs the NuGet feed once for xunit."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from factory.checks import ExecResult
from factory.nodes.check_dotnet import run_dotnet_check

FIXTURES = Path(__file__).parent / "fixtures" / "check_dotnet"
TOOL_MISSING = 127

pytestmark = pytest.mark.check_fixture


def local_exec(project: Path):
    def exec_in_project(command, timeout_seconds):
        try:
            done = subprocess.run(command, cwd=project, capture_output=True, text=True, timeout=timeout_seconds)
        except FileNotFoundError as missing:
            return ExecResult(TOOL_MISSING, "", str(missing))
        return ExecResult(done.returncode, done.stdout, done.stderr)

    return exec_in_project


def check_fixture(name: str, tmp_path: Path):
    project = tmp_path / "project"
    shutil.copytree(FIXTURES / name, project)
    return run_dotnet_check(local_exec(project))


def test_good_project_passes(tmp_path):
    report = check_fixture("good", tmp_path)
    assert (report.outcome.value, report.reason) == ("passed", "5 steps passed")


def test_bad_project_fails_on_its_test(tmp_path):
    report = check_fixture("bad", tmp_path)
    assert (report.outcome.value, report.steps[-1].name) == ("failed", "test")


def test_empty_project_could_not_run(tmp_path):
    assert check_fixture("empty", tmp_path).outcome.value == "could_not_run"
