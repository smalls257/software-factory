"""Sensor: which engine a step ran on and the option flags it was launched with.

Black Box guard: "did the agent get its skill?" was unanswerable after the fact because nothing
kept the engine's command-line options. Only option flags are kept; prompt text, env values and
secret-carrying flag values never are.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

logger = logging.getLogger(__name__)

_ACTIVE_LAUNCH: ContextVar[dict | None] = ContextVar("factory_active_engine_launch", default=None)

# Flags whose value is the prompt itself; the value is dropped along with the flag.
_PROMPT_FLAGS = frozenset({"-p", "--print", "--prompt", "--system-prompt", "--append-system-prompt"})
_SECRET_FLAG_HINTS = ("env", "header", "token", "secret", "key", "password", "auth", "credential")
_MAX_VALUE_CHARS = 300
_REDACTED, _OMITTED = "<redacted>", "<omitted>"


@contextmanager
def capture_engine_launch() -> Iterator[dict]:
    """Collect the engine and flags of the latest launch made on this execution path."""
    bucket: dict = {}
    token = _ACTIVE_LAUNCH.set(bucket)
    try:
        yield bucket
    finally:
        _ACTIVE_LAUNCH.reset(token)


def record_engine_launch(engine: str, argv: list[str], *, label: str = "") -> None:
    """Log the launch at INFO and keep it for the step's evidence; a retry overwrites with the same shape."""
    flags = launch_options(argv)
    logger.info("Engine launch[%s]: engine=%s flags=%s", label or "agent", engine, flags)
    bucket = _ACTIVE_LAUNCH.get()
    if bucket is not None:
        bucket.update(engine=engine, flags=flags)


def engine_launch_evidence(bucket: dict | None) -> dict | None:
    """The `engine_launch` step_evidence entry, or None when no engine was launched."""
    if not bucket:
        return None
    return {"engine_launch": {"engine": bucket["engine"], "flags": list(bucket["flags"])}}


def launch_options(argv: list[str]) -> list[str]:
    """Option flags and their safe values from an engine argv; the binary and stray positionals are dropped."""
    kept: list[str] = []
    pending_flag: str | None = None
    for token in argv:
        if token.startswith("-"):
            kept.append(token)
            pending_flag = token
        elif pending_flag is not None:
            _keep_value(kept, pending_flag, token)
            pending_flag = None
    return _without_prompt_flags(kept)


def _keep_value(kept: list[str], flag: str, value: str) -> None:
    if flag in _PROMPT_FLAGS:
        kept.pop()
    elif _carries_secret(flag):
        kept.append(_REDACTED)
    else:
        kept.append(_OMITTED if _looks_like_prose(value) else value)


def _without_prompt_flags(kept: list[str]) -> list[str]:
    return [token for token in kept if token not in _PROMPT_FLAGS]


def _carries_secret(flag: str) -> bool:
    name = flag.lstrip("-").lower()
    return any(hint in name for hint in _SECRET_FLAG_HINTS)


def _looks_like_prose(value: str) -> bool:
    return "\n" in value or len(value) > _MAX_VALUE_CHARS
