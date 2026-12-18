"""The repository's own instructions for agents: every AGENTS.md and POLICIES.md.

Violation prevented: Silent Fallback. They used to be read from the worker's disk, and a
Codespace has no copy there, so its agents silently ran without them. They are read
where the clone is: the run's sandbox when there is one, the worker's disk otherwise.
"""

from __future__ import annotations

import os

from factory.nodes._shared import run_in_sandbox

# VCS metadata, dependency caches and build output hold no instructions meant for agents.
_SKIP_DIRS = (".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
              "dist", "build", "bin", "obj", ".next", "target", "vendor")
_ABSENT = 3
_READ_IF_PRESENT = 'test -f "$1" || exit 3; cat "$1"'


def load_agents_md(workspace: str, container_id: str | None, *, max_bytes: int = 50_000) -> str:
    """Every AGENTS.md in the repo, shallowest first, as one labeled block within max_bytes."""
    sections: list[str] = []
    budget = max_bytes
    for rel in _agents_md_paths(workspace, container_id):
        body = read_repo_file(workspace, container_id, rel)
        if body is None:
            continue
        section = f"### {rel}\n\n{body.rstrip()}\n"
        if len(section) > budget:
            sections.append(f"### {rel}\n\n[truncated — budget exhausted]\n")
            break
        sections.append(section)
        budget -= len(section)
    return "\n".join(sections)


def load_policies(workspace: str, container_id: str | None) -> str:
    return read_repo_file(workspace, container_id, "POLICIES.md") or ""


def read_repo_file(workspace: str, container_id: str | None, rel: str) -> str | None:
    """The file's text, or None when the repo has no such file. A failed read raises."""
    if container_id:
        return _read_in_sandbox(workspace, container_id, rel)
    path = os.path.join(workspace, rel)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _read_in_sandbox(workspace: str, container_id: str, rel: str) -> str | None:
    result = run_in_sandbox(["sh", "-c", _READ_IF_PRESENT, "sh", rel], cwd=workspace, container_id=container_id)
    if result.returncode == _ABSENT:
        return None
    if result.returncode != 0:
        raise RuntimeError(f"could not read {rel} in the sandbox: exit {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def _agents_md_paths(workspace: str, container_id: str | None) -> list[str]:
    found = _find_in_sandbox(workspace, container_id) if container_id else _find_on_disk(workspace)
    return sorted(found, key=lambda rel: (rel.count("/"), rel))


def _find_in_sandbox(workspace: str, container_id: str) -> list[str]:
    pruned = [arg for name in _SKIP_DIRS for arg in ("-o", "-name", name)][1:]
    cmd = ["find", ".", "-type", "d", "(", *pruned, ")", "-prune", "-o", "-type", "f", "-name", "AGENTS.md", "-print"]
    result = run_in_sandbox(cmd, cwd=workspace, container_id=container_id)
    if result.returncode != 0:
        raise RuntimeError(f"could not list AGENTS.md files in the sandbox: {result.stderr.strip()}")
    return [line.removeprefix("./") for line in result.stdout.splitlines() if line.strip()]


def _find_on_disk(workspace: str) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(workspace):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        if "AGENTS.md" in filenames:
            found.append(os.path.relpath(os.path.join(dirpath, "AGENTS.md"), workspace))
    return found
