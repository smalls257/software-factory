"""Run check_python for real against the fixture projects, in a virtual environment built under tmp_path."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from factory.checks import ExecResult
from factory.nodes.check_python import run_python_check

FIXTURES = Path(__file__).parent / "fixtures" / "check_python"
TOOL_MISSING = 127

pytestmark = pytest.mark.check_fixture


@pytest.fixture(scope="module")
def toolchain(tmp_path_factory) -> Path:
    """A private venv with pytest. Never the repository's shared .venv, which other workers use."""
    venv_dir = tmp_path_factory.mktemp("toolchain") / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
    subprocess.run([str(venv_dir / "bin" / "python"), "-m", "pip", "install", "-q", "pytest"], check=True)
    return venv_dir / "bin"


def local_exec(project: Path, toolchain_bin: Path):
    env = {**os.environ, "PATH": f"{toolchain_bin}{os.pathsep}{os.environ['PATH']}"}

    def exec_in_project(command, timeout_seconds):
        try:
            done = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True, timeout=timeout_seconds)
        except FileNotFoundError as missing:
            return ExecResult(TOOL_MISSING, "", str(missing))
        return ExecResult(done.returncode, done.stdout, done.stderr)

    return exec_in_project


def check_fixture(name: str, tmp_path: Path, toolchain: Path):
    project = tmp_path / "project"
    shutil.copytree(FIXTURES / name, project)
    return run_python_check(local_exec(project, toolchain))


def test_good_project_passes(tmp_path, toolchain):
    report = check_fixture("good", tmp_path, toolchain)
    assert (report.outcome.value, report.reason) == ("passed", "3 steps passed")


def test_bad_project_fails_on_its_test(tmp_path, toolchain):
    report = check_fixture("bad", tmp_path, toolchain)
    assert report.outcome.value == "failed"
    assert report.steps[-1].name == "test"


def test_empty_project_could_not_run(tmp_path, toolchain):
    assert check_fixture("empty", tmp_path, toolchain).outcome.value == "could_not_run"
