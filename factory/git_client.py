"""Unified git CLI wrapper. Injects safe.directory and routes through sandbox."""

from __future__ import annotations

from factory.nodes._shared import run_in_sandbox


def run_git(cmd: list[str], cwd: str, *, container_id: str | None = None) -> str:
    safe_cmd = ["git", "-c", f"safe.directory={cwd}", *cmd[1:]]
    result = run_in_sandbox(safe_cmd, cwd=cwd, container_id=container_id)
    return result.stdout.strip()


def diff_stat(workspace: str, base_branch: str, *, container_id: str | None = None) -> str:
    return run_git(
        ["git", "diff", "--stat", f"{base_branch}...HEAD"],
        workspace,
        container_id=container_id,
    )


def changed_files(
    workspace: str, base_branch: str, *, container_id: str | None = None,
) -> list[str]:
    output = run_git(
        ["git", "diff", "--name-only", f"{base_branch}...HEAD"],
        workspace,
        container_id=container_id,
    )
    return [f for f in output.splitlines() if f.strip()]


def commit_log(workspace: str, base_branch: str, *, container_id: str | None = None) -> str:
    return run_git(
        ["git", "log", "--oneline", f"{base_branch}...HEAD"],
        workspace,
        container_id=container_id,
    )
