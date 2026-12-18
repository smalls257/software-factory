"""A real clone with a real remote, so history questions are answered by git and not by a canned reply."""

from __future__ import annotations

import subprocess
from pathlib import Path

_IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@example.test"]


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *_IDENTITY, *args], cwd=cwd, capture_output=True, text=True, check=True)


def clone_with_main(tmp_path: Path, branch: str = "agent/42-feature") -> Path:
    """A clone of a remote whose main has one commit, checked out on a fresh branch at main."""
    origin = tmp_path / "origin.git"
    seed = tmp_path / "seed"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    (seed / "README.md").write_text("base\n")
    git(seed, "add", ".")
    git(seed, "commit", "-q", "-m", "base")
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(origin)], check=True)
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    git(clone, "checkout", "-q", "-b", branch)
    return clone


def commit_file(clone: Path, name: str = "feature.ts") -> None:
    (clone / name).write_text("export const x = 1;\n")
    git(clone, "add", ".")
    git(clone, "commit", "-q", "-m", f"[factory:coder] {name}")


def local_git_runner(clone: Path):
    """Stands in for run_in_sandbox: the same command, run against the clone on this machine."""
    def run(cmd, cwd=None, container_id=None, timeout=None):
        return subprocess.run(cmd, cwd=clone, capture_output=True, text=True)
    return run
