"""Planted-violation tests for scripts/gates/check_module_size.py (SF-GUARD-R001)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECKER = REPO_ROOT / "scripts" / "gates" / "check_module_size.py"


def _write_lines(target: Path, count: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(f"# line {i}" for i in range(1, count + 1)) + "\n", encoding="utf-8")


def _run_checker(root: Path, *extra_args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(CHECKER), "--root", str(root), *extra_args]
    return subprocess.run(cmd, cwd=cwd or REPO_ROOT, capture_output=True, text=True, check=False)


def test_new_module_over_200_lines_fails(tmp_path: Path) -> None:
    _write_lines(tmp_path / "factory" / "oversized.py", 201)
    result = _run_checker(tmp_path, "--new-files", "factory/oversized.py")
    assert result.returncode == 1
    assert "ERROR" in result.stderr
    assert "factory/oversized.py" in result.stderr
    assert "201" in result.stderr


def test_new_csharp_module_over_200_lines_fails(tmp_path: Path) -> None:
    _write_lines(tmp_path / "orchestrator" / "BigService.cs", 205)
    result = _run_checker(tmp_path, "--new-files", "orchestrator/BigService.cs")
    assert result.returncode == 1
    assert "orchestrator/BigService.cs" in result.stderr


def test_new_typescript_module_over_200_lines_fails(tmp_path: Path) -> None:
    _write_lines(tmp_path / "frontend" / "src" / "BigView.tsx", 201)
    result = _run_checker(tmp_path, "--new-files", "frontend/src/BigView.tsx")
    assert result.returncode == 1
    assert "frontend/src/BigView.tsx" in result.stderr


def test_oversized_frontend_test_and_dist_pass(tmp_path: Path) -> None:
    exempt = [
        "frontend/src/components/__tests__/Big.tsx",
        "frontend/src/state/store.test.ts",
        "frontend/src/state/App.spec.tsx",
        "frontend/dist/assets/index.js",
    ]
    for rel in exempt:
        _write_lines(tmp_path / rel, 250)
    result = _run_checker(tmp_path, "--new-files", *exempt)
    assert result.returncode == 0, result.stderr


def test_new_module_at_exactly_200_lines_passes(tmp_path: Path) -> None:
    _write_lines(tmp_path / "factory" / "boundary.py", 200)
    result = _run_checker(tmp_path, "--new-files", "factory/boundary.py")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


def test_oversized_test_and_exempt_files_pass(tmp_path: Path) -> None:
    exempt = [
        "factory/tests/test_big.py",
        "factory/characterization/test_pin.py",
        "factory/e2e/suite.py",
        "context-service/migrations/001_init.py",
        "orchestrator/src/Migrations.cs",
    ]
    for rel in exempt:
        _write_lines(tmp_path / rel, 250)
    result = _run_checker(tmp_path, "--new-files", *exempt)
    assert result.returncode == 0, result.stderr


def test_modified_module_over_200_lines_warns_and_passes(tmp_path: Path) -> None:
    _write_lines(tmp_path / "factory" / "legacy.py", 250)
    result = _run_checker(tmp_path, "--modified-files", "factory/legacy.py")
    assert result.returncode == 0
    assert "WARNING" in result.stderr
    assert "factory/legacy.py" in result.stderr
    assert "250" in result.stderr


def test_excludes_own_source_and_honors_explicit_root_from_unrelated_cwd(tmp_path: Path) -> None:
    unrelated_cwd = tmp_path / "empty_cwd"
    unrelated_cwd.mkdir()
    rel_self = str(CHECKER.relative_to(REPO_ROOT))
    own_result = _run_checker(REPO_ROOT, "--max-lines", "5", "--new-files", rel_self, cwd=unrelated_cwd)
    assert own_result.returncode == 0, own_result.stderr

    _write_lines(tmp_path / "factory" / "planted.py", 201)
    planted_result = _run_checker(tmp_path, "--new-files", "factory/planted.py", cwd=unrelated_cwd)
    assert planted_result.returncode == 1
