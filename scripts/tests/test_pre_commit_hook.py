"""Verification tests for scripts/hooks/pre-commit wiring and execution."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK = REPO_ROOT / "scripts" / "hooks" / "pre-commit"


def _init_hook_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "scripts" / "hooks").mkdir(parents=True)
    (repo / "scripts" / "gates").mkdir(parents=True)
    for rel in (
        "ruff.toml",
        ".lizard-whitelist.txt",
        "scripts/gates/check_module_size.py",
        "scripts/hooks/pre-commit",
    ):
        shutil.copy2(REPO_ROOT / rel, repo / rel)
    _link_venv_tools(repo)
    subprocess.run(["git", "init", "-q", "."], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    return repo


def _link_venv_tools(repo: Path) -> None:
    venv_bin = repo / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    caller_bin = Path(sys.executable).parent
    for tool in ("python", "ruff", "lizard"):
        candidate = caller_bin / tool
        if not candidate.exists() and (found := shutil.which(tool)):
            candidate = Path(found)
        if candidate.exists():
            (venv_bin / tool).symlink_to(candidate)


def _stage_and_run(repo: Path, rel_path: str, content: str, *, skip_semgrep: bool = True) -> subprocess.CompletedProcess[str]:
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", rel_path], cwd=repo, check=True)
    env = {**os.environ}
    if skip_semgrep:
        env["SKIP_SEMGREP"] = "1"
    else:
        env.pop("SKIP_SEMGREP", None)
    return subprocess.run(["bash", str(repo / "scripts" / "hooks" / "pre-commit")], cwd=repo, env=env, capture_output=True, text=True)


def test_pre_commit_bash_syntax_and_executable() -> None:
    result = subprocess.run(["bash", "-n", str(HOOK)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert os.access(HOOK, os.X_OK)


def test_all_four_gates_are_wired() -> None:
    text = HOOK.read_text(encoding="utf-8")
    assert "semgrep-pinned.sh" in text
    assert "ruff.toml" in text and "--select E9,F" in text
    assert "lizard" in text and "-C 15" in text and ".lizard-whitelist.txt" in text
    assert "check_module_size.py" in text


def test_pre_commit_blocks_ruff_f_violation_even_when_skip_semgrep_set(tmp_path: Path) -> None:
    repo = _init_hook_repo(tmp_path)
    res = _stage_and_run(repo, "factory/bad_import.py", "import os\n\n\ndef ok() -> int:\n    return 1\n")
    assert res.returncode != 0
    assert "F401" in res.stdout or "F401" in res.stderr


def test_pre_commit_blocks_lizard_ccn_over_15(tmp_path: Path) -> None:
    repo = _init_hook_repo(tmp_path)
    branches = "".join(f"    if x == {i}:\n        return {i}\n" for i in range(16))
    res = _stage_and_run(repo, "factory/complex_fn.py", f"def complex_fn(x: int) -> int:\n{branches}    return -1\n")
    assert res.returncode != 0
    assert "complex_fn" in res.stdout or "complex_fn" in res.stderr


def test_pre_commit_blocks_new_module_over_200_lines(tmp_path: Path) -> None:
    repo = _init_hook_repo(tmp_path)
    body = "\n".join(f"VALUE_{i} = {i}" for i in range(201)) + "\n"
    res = _stage_and_run(repo, "factory/huge_module.py", body)
    assert res.returncode != 0
    assert "huge_module.py" in res.stderr


def test_pre_commit_allows_clean_staged_module(tmp_path: Path) -> None:
    repo = _init_hook_repo(tmp_path)
    res = _stage_and_run(repo, "factory/clean_module.py", "def add_one(value: int) -> int:\n    return value + 1\n")
    assert res.returncode == 0, res.stdout + res.stderr
