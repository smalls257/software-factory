"""Which files the quality node measures: the files changed by the last commit.

One path for local and sandbox runs, through nodes._shared.run_in_sandbox --
the seam every worker-side git call uses (git_client.run_git). Locally it
wraps the command with the active isolation strategy, so under
FACTORY_ISOLATION=unix_user git runs as the agent user who owns the
workspace; safe.directory is set as git_client does, because git refuses a
repository owned by another user ("dubious ownership").
"""

from __future__ import annotations

import os
import subprocess

from factory.agent_workspace import CONTAINER_WORKSPACE
from factory.nodes._shared import run_in_sandbox
from factory.nodes.quality_sandbox import QualityAnalysisUnavailable

# A listing is two quick git commands; past this, git is hung (a lock, a stuck
# filesystem), and an unbounded wait would stall the gate instead of failing it.
LISTING_TIMEOUT_S = 30
_REAPED_EXIT = 124  # docker backend's exit code for a timed-out, reaped exec


def changed_files(workspace: str, container_id: str | None) -> list[str]:
    """Files changed by HEAD, else every tracked file; a failed listing raises.

    The diff-to-ls-files fallback is deliberate (an empty diff, or a
    single-commit repo with no HEAD~1). A listing that itself failed must not
    read as "no files to analyze", which passes the gate unmeasured.
    """
    root = CONTAINER_WORKSPACE if container_id else workspace
    result = _git(root, container_id, "diff", "--name-only", "--diff-filter=ACMR", "HEAD~1")
    if result.returncode != 0 or not result.stdout.strip():
        result = _git(root, container_id, "ls-files")
    if result.returncode == _REAPED_EXIT and container_id:
        raise QualityAnalysisUnavailable(f"listing changed files timed out after {LISTING_TIMEOUT_S}s")
    if result.returncode != 0:
        raise QualityAnalysisUnavailable(
            f"could not list changed files (git exit {result.returncode}): {result.stderr.strip()}")
    return [
        os.path.join(root, name.strip())
        for name in result.stdout.strip().split("\n")
        if name.strip() and not name.strip().startswith(".")
    ]


def _git(root: str, container_id: str | None, *args: str) -> subprocess.CompletedProcess[str]:
    # One command serves both modes: safe.directory is what lets the worker list an
    # agent-owned local workspace, and is redundant but harmless in the container.
    command = ["git", "-c", f"safe.directory={root}", *args]
    try:
        return run_in_sandbox(command, cwd=root, container_id=container_id, timeout=LISTING_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        raise QualityAnalysisUnavailable(
            f"listing changed files timed out after {LISTING_TIMEOUT_S}s (git {args[0]})") from exc
    except OSError as exc:  # git, sudo or docker not installed
        raise QualityAnalysisUnavailable(f"could not run git {args[0]}: {exc}") from exc
