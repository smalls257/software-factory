"""Retention runner — orchestrates every pruner once. Crash-tolerant: one
pruner failure is logged and the rest still run."""
from __future__ import annotations

import logging
import os
from typing import Any
from urllib.parse import urlsplit

from factory.retention.config import RetentionConfig

logger = logging.getLogger(__name__)

_UNREACHABLE_ERRORS = (
    "could not translate host name",
    "name or service not known",
    "nodename nor servname",
    "temporary failure in name resolution",
    "no address associated",
    "getaddrinfo",
    "unknown host",
    "connection refused",
    "could not connect to server",
    "network is unreachable",
    "no route to host",
)


def run_once() -> dict:
    cfg = RetentionConfig.from_env()
    redis_max_len = int(os.environ.get("FACTORY_RETENTION_REDIS_MAX_LEN", "1000"))
    summary = {
        "postgres": _safe("postgres", lambda: _prune_postgres(cfg.postgres_days)),
        "redis":    _safe("redis",    lambda: _prune_redis(redis_max_len)),
        "langfuse": _safe("langfuse", lambda: _prune_langfuse(cfg.langfuse_days)),
        "docker":   _safe("docker",   lambda: _run_docker(cfg.docker_days)),
        "tmpdir":   _safe("tmpdir",   lambda: _prune_tmpdirs(cfg.tmpdir_hours)),
    }
    logger.info("retention.run_once: %s", summary)
    return summary


def _safe(label: str, fn) -> Any:
    try:
        return fn()
    except Exception:
        logger.warning("retention.%s failed", label, exc_info=True)
        return "error"


def _run_docker(days: int) -> str:
    # Adapter: _prune_docker returns None, but the summary convention is a status string.
    _prune_docker(days)
    return "ok"


def _prune_postgres(days: int) -> int:
    dsn = os.environ.get("FACTORY_RETENTION_POSTGRES_DSN")
    if not dsn:
        logger.info("retention.postgres: FACTORY_RETENTION_POSTGRES_DSN not set — skipping")
        return 0
    import psycopg  # psycopg3 — already a factory dependency
    from factory.retention.postgres import prune_postgres
    with psycopg.connect(dsn) as conn:
        return prune_postgres(conn, days=days)


def _prune_redis(max_len: int) -> int:
    url = os.environ.get("FACTORY_REDIS_URL")
    if not url:
        logger.info("retention.redis: FACTORY_REDIS_URL not set — skipping")
        return 0
    import redis
    client = redis.Redis.from_url(url)
    from factory.retention.redis_streams import prune_redis_streams
    return prune_redis_streams(client, max_len=max_len)


def _dsn_host(dsn: str) -> str | None:
    parsed_host = urlsplit(dsn).hostname
    if parsed_host:
        return parsed_host
    for token in dsn.split():
        if token.startswith("host="):
            return token.partition("=")[2].strip("'\"")
    return None


def _is_inactive_langfuse_host(dsn: str, exc: BaseException) -> bool:
    if _dsn_host(dsn) != "langfuse-db":
        return False
    if isinstance(exc, ConnectionRefusedError):
        return True
    lowered = str(exc).lower()
    return any(marker in lowered for marker in _UNREACHABLE_ERRORS)


def _prune_langfuse(days: int) -> int:
    dsn = os.environ.get("FACTORY_RETENTION_LANGFUSE_DSN")
    if not dsn:
        logger.info("retention.langfuse: FACTORY_RETENTION_LANGFUSE_DSN not set — skipping")
        return 0
    import psycopg
    from factory.retention.langfuse import prune_langfuse_traces
    try:
        with psycopg.connect(dsn) as conn:
            return prune_langfuse_traces(conn, days=days)
    except (psycopg.OperationalError, OSError) as exc:
        if _is_inactive_langfuse_host(dsn, exc):
            logger.info(
                "Skipping Langfuse DB retention: host unreachable (observability profile inactive)",
                extra={"host": "langfuse-db", "reason": str(exc)},
            )
            return 0
        raise


def _prune_docker(days: int) -> None:
    from factory.retention.docker_clean import prune_docker
    prune_docker(days=days)


def _prune_tmpdirs(hours: int) -> int:
    from factory.retention.tmpdir import prune_tmpdirs
    roots_env = os.environ.get("FACTORY_RETENTION_TMPDIR_ROOTS", "/tmp")
    roots = [r.strip() for r in roots_env.split(",") if r.strip()]
    return prune_tmpdirs(roots=roots, hours=hours, prefix="factory-")


def _seconds_until_2am_utc() -> float:
    from datetime import datetime, timezone, timedelta
    now = datetime.now(timezone.utc)
    target = now.replace(hour=2, minute=0, second=0, microsecond=0)
    if target <= now:
        target = target + timedelta(days=1)
    return (target - now).total_seconds()


def loop() -> None:
    import time
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    while True:
        sleep_for = _seconds_until_2am_utc()
        logger.info("retention.loop: sleeping %.0fs until 02:00 UTC", sleep_for)
        time.sleep(sleep_for)
        run_once()


if __name__ == "__main__":
    if os.environ.get("FACTORY_RETENTION_MODE", "loop") == "once":
        logging.basicConfig(level=logging.INFO)
        run_once()
    else:
        loop()
