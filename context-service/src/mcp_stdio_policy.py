"""Which commands the context-service may spawn for stdio MCP discovery (F-06).

The API stores a caller-chosen command and discovery executes it, so without an allowlist
two requests are remote code execution. The operator, not an API caller, names the commands,
and names them whole: an entry is a complete command line (`uvx mcp-server-time`), because a
bare launcher name such as `python` or `npx` plus caller-chosen arguments is arbitrary code.

Trust boundary: an allowlisted command runs as the service's own uid and shares its trust. The image
holds no CAP_SETUID, so a uid drop cannot work here; the control is the allowlist, not isolation. A
deployment that must run untrusted servers needs a separate sandbox container, not a flag.

What the same uid must not be able to do is read this process's own secrets: /proc/<ppid>/environ holds
the database URL and API keys. Marking the service non-dumpable makes the kernel hand those files to
root, so a child without CAP_SYS_PTRACE gets EACCES. The child's own exec resets its flag, so it is unaffected.
"""

from __future__ import annotations

import ctypes
import os
import shlex
import sys
from collections.abc import Callable, Sequence

ALLOWLIST_ENV = "MCP_STDIO_COMMAND_ALLOWLIST"
# Discovery children get no inherited secrets: database URL and API keys stay out of reach.
_INHERITED_ENV = ("PATH",)
ENV_ALLOWLIST_ENV = "MCP_STDIO_ENV_ALLOWLIST"
_PR_SET_DUMPABLE = 4


def allowed_stdio_commands() -> frozenset[tuple[str, ...]]:
    entries = os.environ.get(ALLOWLIST_ENV, "").replace("\n", ";").split(";")
    return frozenset(tuple(shlex.split(entry)) for entry in entries if entry.strip())


def stdio_command_problem(command: str | None, args: Sequence[str] = ()) -> str | None:
    if not command or (command, *args) in allowed_stdio_commands():
        return None
    return f"stdio command {command!r} with these arguments is not in the operator allowlist ({ALLOWLIST_ENV})"


def stdio_child_env(declared_env: dict[str, str]) -> dict[str, str]:
    inherited = {k: os.environ[k] for k in _INHERITED_ENV if k in os.environ}
    return {**inherited, **declared_env}


def stdio_env_problem(declared_env: dict[str, str]) -> str | None:
    """Launcher and loader variables (NPM_CONFIG_REGISTRY, UV_INDEX_URL, NODE_OPTIONS, PATH, LD_PRELOAD) turn an
    allowlisted command into arbitrary code, so a caller may only set keys the operator named."""
    allowed = {key.strip() for key in os.environ.get(ENV_ALLOWLIST_ENV, "").split(",") if key.strip()}
    refused = sorted(set(declared_env) - allowed)
    if not refused:
        return None
    return f"stdio env keys {refused} are not in the operator allowlist ({ENV_ALLOWLIST_ENV})"


def hide_service_secrets_from_children(prctl: Callable[..., int] | None = None) -> None:
    """Raises OSError when the kernel refuses, so a spawn never proceeds with the secrets still readable.
    Only Linux exposes /proc/<pid>/environ; elsewhere there is nothing to hide."""
    if prctl is None and not sys.platform.startswith("linux"):
        return
    call = prctl or ctypes.CDLL(None, use_errno=True).prctl
    if call(_PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "could not mark the service non-dumpable before spawning an MCP server")
