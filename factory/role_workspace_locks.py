"""Write restrictions a role's config places on the sandbox workspace.

Prevents a Silent Fallback: a lock that could not be applied is logged with the
sandbox's own words, and a prior role's lock is always undone first.
"""

from __future__ import annotations

import logging

from factory.agent_workspace import exec_in_sandbox
from factory.agents.backends.pi import CONTAINER_WORKSPACE
from factory.locked_paths import readonly_paths, readonly_pathspecs

_logger = logging.getLogger(__name__)


def _enforce_readonly(
    role_cfg: dict,
    container_id: str | None,
    role_name: str,
) -> None:
    """Apply filesystem write restrictions declared in the role config.

    First restores write access on all files (undoing any prior role's lock),
    then marks each file selected by role_cfg["readonly"] (folders and file-set tokens) read-only.
    This only discourages the agent, which can undo it; factory.locked_paths enforces it.
    """
    # Without a container there is nothing to chmod; factory.locked_paths undoes changes in the
    # workspace itself, which is the enforcement that holds in every sandbox mode.
    if not container_id:
        return

    result = exec_in_sandbox(
        container_id,
        ["find", ".", "-type", "f", "!", "-perm", "-u+w",
         "-exec", "chmod", "u+w", "{}", "+"],
        cwd=CONTAINER_WORKSPACE,
    )
    if result.returncode != 0:
        _logger.warning("Could not restore workspace writability: %s", _said(result))

    _lock_files(role_cfg, container_id, role_name)


def _lock_files(role_cfg: dict, container_id: str, role_name: str) -> None:
    pathspecs = readonly_pathspecs(readonly_paths(role_cfg.get("readonly")))
    if not pathspecs:
        return
    # ls-files, not find: a pathspec naming a folder the repository does not have selects nothing, without an error.
    listed = exec_in_sandbox(
        container_id,
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *pathspecs],
        cwd=CONTAINER_WORKSPACE,
    )
    if listed.returncode != 0:
        _logger.warning("Could not list files to lock %s: %s", pathspecs, _said(listed))
        return
    files = [path for path in listed.stdout.split("\0") if path]
    for chunk in _chunks(files):
        _chmod_read_only(container_id, chunk, role_name)
    _logger.info("Locked %d files read-only for role %s", len(files), role_name)


# A symlink is skipped: chmod follows it, so the lock would land on its target (possibly outside the
# lock set or the repository), and the restore step, which walks `find -type f`, would never undo it.
_LOCK_SCRIPT = 'for path in "$@"; do [ -L "$path" ] || chmod a-w "$path"; done'


def _chmod_read_only(container_id: str, files: list[str], role_name: str) -> None:
    # "./" rather than "--": BSD chmod treats "--" as a file, and the prefix alone stops a leading "-" reading as a flag.
    command = ["sh", "-c", _LOCK_SCRIPT, "lock", *(f"./{path}" for path in files)]
    result = exec_in_sandbox(container_id, command, cwd=CONTAINER_WORKSPACE)
    if result.returncode != 0:
        _logger.warning("Could not lock files for role %s: %s", role_name, _said(result))


def _chunks(items: list[str], size: int = 500) -> list[list[str]]:
    return [items[start:start + size] for start in range(0, len(items), size)]


def _said(result) -> str:
    return result.stderr.strip() or result.stdout.strip()
