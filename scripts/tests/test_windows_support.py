"""Windows is supported through WSL2 only; these pins keep a Windows-tooling clone exact (audit Part 2).

Violation prevented: Silent Fallback by line ending, and a Paper Tiger doc that promises a Windows
route no check exercises.
"""
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.windows.check_lf_checkout import find_defects, is_linux_executed

REPO = Path(__file__).resolve().parents[2]


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def clone(tmp_path):
    _git(tmp_path, "init", "-q")
    return tmp_path


@pytest.mark.parametrize("name,body,expected", [
    ("run.sh", b"#!/bin/bash\r\necho hi\r\n", "CRLF"),
    ("Dockerfile.worker", b"\xef\xbb\xbfFROM x\n", "BOM"),
    ("entrypoint.sh", b"#!/bin/bash\n", None),
])
def test_the_checker_fails_on_a_planted_crlf_or_bom(clone, name, body, expected):
    (clone / name).write_bytes(body)
    _git(clone, "add", "-f", name)
    defects = find_defects(clone)
    assert (expected is None) == (defects == [])
    assert expected is None or expected in defects[0]


def test_the_checker_ignores_files_no_container_runs():
    assert not is_linux_executed("docs/notes.md")
    assert is_linux_executed("factory/docker/Dockerfile.sandbox-python")
    assert is_linux_executed("scripts/hooks/pre-commit")


@pytest.mark.parametrize("path", [
    "factory/docker/entrypoint.sh", "factory/docker/Dockerfile", "scripts/prune.sh",
    "context-service/migrations/005_providers.sql", "docker-compose.yml", "sdk/src/factory_sdk/cli.py",
])
def test_gitattributes_pins_lf_for_what_linux_executes(path):
    out = subprocess.run(["git", "check-attr", "eol", path], cwd=REPO, capture_output=True, text=True, check=True)
    assert out.stdout.strip().endswith("eol: lf")


def test_no_tracked_linux_executed_file_has_crlf_or_a_bom():
    assert find_defects(REPO) == []


def test_the_native_windows_check_fails_where_the_refusal_cannot_trigger():
    script = REPO / "scripts/windows/check_init_refuses_native_windows.py"
    run = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                         env={"PYTHONPATH": str(REPO / "sdk/src"), "PATH": "/usr/bin:/bin"})
    assert sys.platform == "win32" or run.returncode == 1


def test_the_docs_give_the_windows_wsl2_route():
    guide = (REPO / "docs/getting-started.md").read_text()
    assert "## Windows (WSL2)" in guide and "core.autocrlf" in guide and "not CI-verified" in guide
    assert "Windows (WSL2)" in (REPO / "README.md").read_text()
