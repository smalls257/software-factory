"""Shell scripts and result checks shared by every sandbox that moves files over a shell.

Docker and Codespaces both read and write sandbox files by streaming through a
remote shell. Sharing the scripts keeps "file absent" meaning the same thing on
both: a distinct exit code, never an empty string that a caller could mistake
for an empty file.
"""

from __future__ import annotations

import os
import shlex
import subprocess

FILE_IO_TIMEOUT_SECONDS = 60
MISSING_FILE_EXIT_CODE = 3


def write_script(path: str) -> str:
    """Create parents, then stream stdin to `path`; owner-only because the files
    written here (provider config, env handoff) carry credentials."""
    parent = shlex.quote(os.path.dirname(path) or ".")
    return f"umask 077 && mkdir -p {parent} && cat > {shlex.quote(path)}"


def read_script(path: str) -> str:
    return f"[ -f {shlex.quote(path)} ] || exit {MISSING_FILE_EXIT_CODE}; cat {shlex.quote(path)}"


def require_written(result: subprocess.CompletedProcess[str], path: str) -> None:
    if result.returncode != 0:
        raise RuntimeError(f"failed to write sandbox file {path}: {result.stderr.strip()}")


def text_or_none(result: subprocess.CompletedProcess[str], path: str) -> str | None:
    """File content, None when absent, RuntimeError when the read itself failed."""
    if result.returncode == MISSING_FILE_EXIT_CODE:
        return None
    if result.returncode != 0:
        raise RuntimeError(f"failed to read sandbox file {path}: {result.stderr.strip()}")
    return result.stdout
