"""Per-step PI token and turn accumulator across role retry attempts."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

_ACTIVE_ROLE_USAGE: ContextVar[dict[str, int] | None] = ContextVar(
    "factory_active_role_usage", default=None,
)


@contextmanager
def capture_role_usage() -> Iterator[dict[str, int]]:
    """Accumulate PI token and turn counts across role retries on this execution path."""
    bucket = {"total_tokens": 0, "total_turns": 0}
    token = _ACTIVE_ROLE_USAGE.set(bucket)
    try:
        yield bucket
    finally:
        _ACTIVE_ROLE_USAGE.reset(token)


def record_role_usage(tokens: int, turns: int) -> None:
    """Add one PI attempt's token and turn counts into the active step bucket, if any."""
    bucket = _ACTIVE_ROLE_USAGE.get()
    if bucket is None:
        return
    bucket["total_tokens"] += int(tokens or 0)
    bucket["total_turns"] += int(turns or 0)


def usage_evidence(usage: dict[str, int] | None) -> dict[str, int] | None:
    """Return step_evidence token/turn fields when non-zero usage was observed."""
    if not usage:
        return None
    tokens = int(usage.get("total_tokens", 0) or 0)
    turns = int(usage.get("total_turns", 0) or 0)
    if tokens <= 0 and turns <= 0:
        return None
    return {"total_tokens": tokens, "total_turns": turns}
