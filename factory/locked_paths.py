"""Undoes what an agent changed in folders it may only read.

File permissions cannot enforce this: the agent owns its workspace and can unlock it, and shared
folders on a Mac ignore the permission. So the platform compares before and after, and puts back
whatever changed.
"""

from __future__ import annotations

import logging
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator
from uuid import uuid4

from factory.agent_workspace import CONTAINER_WORKSPACE, exec_in_sandbox
from factory.file_sets import pathspecs_for_test_files

logger = logging.getLogger(__name__)

# The agent's report is written here by the platform's own tool, even for agents that may change nothing.
_REPORT_FOLDER = ".pi-output"


class LockedPathsError(RuntimeError):
    """The locked folders could not be compared or put back, so the agent's work cannot be trusted."""


class ReadonlyConfigError(LockedPathsError):
    """The read-only setting is not a list of folders and file-set tokens, so what to protect is unknown."""


@dataclass(frozen=True)
class LockedPaths:
    container_id: str | None
    folders: tuple[str, ...]
    before: str
    workspace: str | None = None


# Folder names cannot say "the test files" when a repository keeps tests beside the code (src/todos.test.ts),
# so a role names the file set itself. Entries starting with "@" are tokens; anything else is a folder.
TEST_FILES = "@test-files"
ALL_BUT_TEST_FILES = "@all-but-test-files"
_FILE_SET_TOKENS = (TEST_FILES, ALL_BUT_TEST_FILES)


def readonly_paths(raw: object) -> list[str]:
    """None/False -> [], True -> ["."], list[str] -> as given, anything else raises ReadonlyConfigError.

    A "@" entry must be a known file-set token; an unknown one would otherwise lock nothing without a word.
    """
    if raw is None or raw is False:
        return []
    if raw is True:  # pins cut before read-only became a folder list may still carry a bare true
        return ["."]
    if isinstance(raw, list) and all(isinstance(item, str) for item in raw):
        _reject_unknown_tokens(raw)
        return list(raw)
    raise ReadonlyConfigError(f"readonly must be a list of folders and file-set tokens, got {raw!r}")


def _reject_unknown_tokens(entries: list[str]) -> None:
    unknown = [entry for entry in entries if entry.startswith("@") and entry not in _FILE_SET_TOKENS]
    if unknown:
        raise ReadonlyConfigError(f"unknown read-only file set {unknown}; known: {list(_FILE_SET_TOKENS)}")


def readonly_pathspecs(entries: list[str]) -> list[str]:
    """Resolve readonly_paths() entries to git pathspecs. Plain folders pass through unchanged."""
    if "." in entries or all(token in entries for token in _FILE_SET_TOKENS):
        return ["."]  # the whole workspace already covers every file set
    folders = [entry for entry in entries if not entry.startswith("@")]
    if ALL_BUT_TEST_FILES in entries:
        return _everything_but_test_files(folders)
    return [*folders, *(pathspecs_for_test_files() if TEST_FILES in entries else [])]


def _everything_but_test_files(folders: list[str]) -> list[str]:
    # A git exclude subtracts from every positive pathspec, so a folder entry beside it would silently lose its tests.
    if folders:
        raise ReadonlyConfigError(f"{ALL_BUT_TEST_FILES} cannot be combined with folders {folders}")
    return [".", *pathspecs_for_test_files(magic="exclude,glob")]


@contextmanager
def locked_paths_kept(
    role_cfg: dict, container_id: str | None, workspace: str | None = None,
) -> Iterator[list[str]]:
    """Run an agent inside this. The list it yields names what was undone, also when the agent failed.

    Without a container the same snapshot-and-undo runs in `workspace`.
    """
    undone: list[str] = []
    locked = remember_locked_paths(role_cfg, container_id, workspace)
    try:
        yield undone
    finally:
        undone.extend(undo_locked_changes(locked))


def remember_locked_paths(
    role_cfg: dict, container_id: str | None, workspace: str | None = None,
) -> LockedPaths | None:
    """Record the locked folders as they are now, uncommitted work included."""
    folders = tuple(readonly_pathspecs(readonly_paths(role_cfg.get("readonly"))))
    if not folders:
        return None
    if not container_id and not workspace:
        raise LockedPathsError(f"read-only folders {list(folders)} cannot be enforced without a sandbox or workspace")
    return LockedPaths(container_id, folders, _snapshot(container_id, workspace), workspace)


def undo_locked_changes(locked: LockedPaths | None) -> list[str]:
    """Put the locked folders back and return the files that had been changed."""
    if locked is None:
        return []
    changes = _changes_since(locked)
    added = [path for status, path in changes if status == "A"]
    altered = [path for status, path in changes if status != "A"]
    if added:
        _run(locked, ["rm", "-f", "--", *added])
    if altered:
        # Literal: these names came out of git, and read as globs "src/*.ts" would also restore src/todos.test.ts.
        _run(locked,
             ["git", "--literal-pathspecs", "restore", f"--source={locked.before}", "--worktree", "--", *altered])
    if changes:
        logger.warning("Undid changes to read-only files: %s", [path for _, path in changes])
    return [path for _, path in changes]


def with_undo_note(result: dict, undone: list[str]) -> dict:
    """Tell the next agent and the reader, whose view of the work would otherwise be wrong."""
    report = result.get("agent_report")
    if not undone or not isinstance(report, dict):
        return result
    note = f"[Platform: undid this agent's changes to files it may only read: {', '.join(undone)}]"
    return {**result, "agent_report": {**report, "summary": f"{report.get('summary') or ''}\n\n{note}".strip()}}


def _changes_since(locked: LockedPaths) -> list[tuple[str, str]]:
    after = _snapshot(locked.container_id, locked.workspace)
    fields = _run(locked, [
        "git", "diff", "--name-status", "--no-renames", "-z", locked.before, after,
        "--", *locked.folders, f":(exclude){_REPORT_FOLDER}",
    ]).split("\0")
    return list(zip(fields[0::2], fields[1::2]))


def _snapshot(container_id: str | None, workspace: str | None) -> str:
    """A git tree of the whole workspace, made in a spare index so nothing looks staged."""
    script = (
        'index="$(git rev-parse --absolute-git-dir)/$1"; trap \'rm -f "$index"\' EXIT; '
        'cp "$(git rev-parse --git-path index)" "$index" 2>/dev/null; '
        'export GIT_INDEX_FILE="$index"; git add -A . && git write-tree'
    )
    target = LockedPaths(container_id, (), "", workspace)
    return _run(target, ["sh", "-c", script, "snapshot", f"locked-{uuid4().hex}"]).strip()


def _said(result: subprocess.CompletedProcess[str]) -> str:
    # Docker reports that it could not start a command on stdout, not stderr.
    return (result.stderr.strip() or result.stdout.strip())[:500] or f"exit code {result.returncode}"


def _run(target: LockedPaths, cmd: list[str]) -> str:
    result = _execute(target, cmd)
    if result.returncode != 0:
        raise LockedPathsError(f"could not check the read-only folders: {_said(result)}")
    return result.stdout


def _execute(target: LockedPaths, cmd: list[str]) -> subprocess.CompletedProcess[str]:
    if target.container_id:
        return exec_in_sandbox(target.container_id, cmd, cwd=CONTAINER_WORKSPACE)
    from factory.nodes._shared import run_in_sandbox  # imported late: nodes import this module's callers
    return run_in_sandbox(cmd, cwd=target.workspace or "")
