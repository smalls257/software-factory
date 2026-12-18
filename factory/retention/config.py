"""Retention config — per-store windows with a global fallback."""
from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_GLOBAL_DAYS = 30
DEFAULT_DOCKER_DAYS = 7
DEFAULT_TMPDIR_HOURS = 24


def _int_or(name: str, fallback: int) -> int:
    raw = os.environ.get(name, "")
    if not raw.strip():
        return fallback
    try:
        return int(raw)
    except ValueError:
        return fallback


@dataclass(frozen=True)
class RetentionConfig:
    postgres_days: int
    redis_days: int
    langfuse_days: int
    docker_days: int
    tmpdir_hours: int

    @classmethod
    def from_env(cls) -> RetentionConfig:
        global_days = _int_or("FACTORY_RETENTION_DAYS", DEFAULT_GLOBAL_DAYS)
        return cls(
            postgres_days=_int_or("FACTORY_RETENTION_POSTGRES_DAYS", global_days),
            redis_days=_int_or("FACTORY_RETENTION_REDIS_DAYS", global_days),
            langfuse_days=_int_or("FACTORY_RETENTION_LANGFUSE_DAYS", global_days),
            docker_days=_int_or("FACTORY_RETENTION_DOCKER_DAYS", DEFAULT_DOCKER_DAYS),
            tmpdir_hours=_int_or("FACTORY_RETENTION_TMPDIR_HOURS", DEFAULT_TMPDIR_HOURS),
        )
