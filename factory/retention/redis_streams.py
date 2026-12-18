"""XTRIM factory run-event streams to a bounded length.

Redis streams are not timestamp-queryable the way SQL tables are, so we trim
by length instead of age. For a solo-dev workload 1000 entries per stream is
plenty of recent scrollback."""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def prune_redis_streams(redis_client, max_len: int,
                        match_pattern: str = "factory:run:*:events") -> int:
    """XTRIM every stream matching `match_pattern` to approximately `max_len`.
    Returns total entries trimmed."""
    if redis_client is None:
        return 0
    total = 0
    for raw_key in redis_client.scan_iter(match=match_pattern):
        total += _trim_if_stream(redis_client, raw_key, max_len)
    return total


def _trim_if_stream(redis_client, raw_key, max_len: int) -> int:
    key = _decode(raw_key)
    if not _is_stream(redis_client, raw_key, key):
        return 0
    return _xtrim(redis_client, key, max_len)


def _is_stream(redis_client, raw_key, key: str) -> bool:
    try:
        type_ = redis_client.type(raw_key)
    except Exception:
        logger.warning("retention.redis: type() failed for %s", key, exc_info=True)
        return False
    return _decode(type_) == "stream"


def _xtrim(redis_client, key: str, max_len: int) -> int:
    try:
        trimmed = redis_client.xtrim(key, maxlen=max_len, approximate=True)
    except Exception:
        logger.warning("retention.redis: xtrim failed for %s", key, exc_info=True)
        return 0
    n = int(trimmed or 0)
    logger.info("retention.redis: trimmed %s to ~%d entries (%d removed)", key, max_len, n)
    return n


def _decode(value) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)
