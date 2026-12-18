"""SF-SEAM-R002 must locate lizard in CI (no .venv) and fail loudly, not crash or pass, without it."""
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.gates import check_seam_caps


def _repo_with_one_small_seam(tmp_path: Path) -> Path:
    (tmp_path / "scripts/gates").mkdir(parents=True)
    (tmp_path / "scripts/gates/seam_files.txt").write_text("seam.py\n")
    (tmp_path / "seam.py").write_text("def translate(x):\n    return x\n")
    return tmp_path


def test_measures_with_the_running_interpreter_when_the_repo_has_no_venv(tmp_path):
    # CI has no .venv: lizard is pip-installed into the interpreter running the gate.
    root = _repo_with_one_small_seam(tmp_path)
    result = subprocess.run(
        [sys.executable, check_seam_caps.__file__, "--root", str(root)],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout


def test_a_missing_interpreter_is_a_clear_exit_not_a_traceback(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "executable", str(tmp_path / "no-such-python"))
    with pytest.raises(SystemExit) as exit_info:
        check_seam_caps._lizard(tmp_path, ["seam.py"])
    assert "lizard is not importable" in str(exit_info.value)
    assert "no interpreter found" in str(exit_info.value)


def test_an_interpreter_without_lizard_fails_instead_of_passing(tmp_path, monkeypatch):
    fake_python = tmp_path / "python"
    fake_python.write_text("#!/bin/sh\nexit 1\n")
    fake_python.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(fake_python))
    with pytest.raises(SystemExit) as exit_info:
        check_seam_caps._lizard(tmp_path, ["seam.py"])
    assert str(fake_python) in str(exit_info.value)
    assert "Refusing to pass" in str(exit_info.value)
