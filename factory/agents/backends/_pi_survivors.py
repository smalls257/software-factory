"""Survivor logging after a PI kill: which child processes outlived it, with their argv redacted."""

from __future__ import annotations

import os
import re

import psutil

from factory.agents.backends._pi_logging import logger


# Grace between a successful submit and killing the process. Two test_writer runs were SIGKILLed ~5s
# after finishing (exit=-9) by an unnamed sleep; naming it makes the wait findable and tunable.
PI_STDIN_CLOSE_GRACE_SECONDS = int(os.environ.get("PI_STDIN_CLOSE_GRACE_SECONDS", "5"))


def _log_surviving_children(root_pid: int) -> None:
    """Name every process still alive under root_pid, before it is killed.

    Task #82: the prior code logged the pid it was ABOUT to kill and nothing
    else — by the time anyone read that line, the process was gone and its
    identity (was it `pi` itself, or a lingering `dotnet test`/MSBuild child
    it spawned?) was unrecoverable. Logging cmdline here, before the kill,
    is what lets the next occurrence name the straggler instead of producing
    another unexplained exit=-9.
    """
    try:
        root = psutil.Process(root_pid)
        survivors = [root] + root.children(recursive=True)
    except psutil.NoSuchProcess:
        return
    logger.warning(
        "PI did not exit %ds after stdin close — killing pid %d and %d "
        "surviving descendant(s)", PI_STDIN_CLOSE_GRACE_SECONDS, root_pid, len(survivors) - 1,
    )
    for survivor in survivors:
        _log_one_survivor(survivor)


_ENV_FLAG_NAMES = {"-e", "--env"}


# A remote transport carries the env inside one shell-string argument
# ("... exec env KEY=value pi ...") instead of -e flags.
_SHELL_ENV_ASSIGNMENT = re.compile(r"\b([A-Z][A-Z0-9_]*)=(?:'[^']*'|\S+)")


def _redact_env_flag_value(arg: str) -> str:
    """Keep a `KEY=value` argument's key name; drop its value.

    The key name is what a reader needs to confirm "this is the sandbox exec
    carrying LANGFUSE/OPENAI credentials" — the value is a live secret and
    must never reach a log line (task #120).
    """
    if "=" not in arg:
        return arg
    key, _, _ = arg.partition("=")
    return f"{key}=<redacted>"


def _redact_arg(arg: str, prev: str | None) -> str:
    if prev in _ENV_FLAG_NAMES:
        return _redact_env_flag_value(arg)
    if " " in arg:
        return _SHELL_ENV_ASSIGNMENT.sub(r"\1=<redacted>", arg)
    return arg


def format_process_for_log(argv: list[str]) -> str:
    """Render a process argv for logging with env-flag values stripped.

    Task #82 needed enough of the cmdline to tell "this is the sandbox exec
    running pi" from an unrelated straggler — pid, argv[0], and the flag
    shape are what that diagnosis actually used. Task #120 found the naive
    `" ".join(cmdline())` this replaced was also printing every `-e
    KEY=value` pair verbatim, which is how provider API keys and Langfuse
    credentials ended up in plaintext in worker logs. Centralizing the
    formatting here (rather than fixing the one call site) means the raw
    cmdline is never the convenient thing to log for any future caller.
    """
    if not argv:
        return "<no argv>"
    formatted: list[str] = []
    prev = None
    for arg in argv:
        formatted.append(_redact_arg(arg, prev))
        prev = arg
    return " ".join(formatted)


def _log_one_survivor(survivor: "psutil.Process") -> None:
    """Log a single surviving process's pid and cmdline (or name if cmdline is gone)."""
    try:
        cmdline = survivor.cmdline()
        identity = format_process_for_log(cmdline) if cmdline else f"<{survivor.name()}>"
        logger.warning("  surviving pid %d: %s", survivor.pid, identity)
    except psutil.NoSuchProcess:
        pass
