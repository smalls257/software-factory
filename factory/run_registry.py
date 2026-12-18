"""Redis-backed freshness registry of currently-active factory run_ids.

A run_id counts as active only while it has been renewed (re-registered)
within `stale_after_seconds`. This is a sorted set (ZADD), score = last-seen
unix timestamp, not a plain SET — a plain SET can only gain members, so a
Temporal TERMINATE that kills an activity before its `finally`-block
`unregister` runs leaves the entry behind forever, and the orphan sweep
(factory/agent_workspace/docker.py:sweep_orphaned_sandboxes) would treat that
container as permanently live. A staleness window lets a run that stopped
renewing age out on its own, whether it stopped via TERMINATE, crash, or any
other path that skips `unregister`.

Used by the orphan sweeper to distinguish live runs from leftover sandbox
containers. When Redis is unreachable the registry becomes a no-op and the
worker falls back to the boot-only sweep behavior.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Protocol

logger = logging.getLogger(__name__)

DEFAULT_KEY = "factory:active_runs"

# Heartbeat renewal ticks every 30s. 15 minutes is 30x that interval —
# comfortably wide against a few missed beats under load, while still short enough
# that a dead run is never pinned "active" for hours the way the unbounded SET was.
STALE_AFTER_SECONDS = 15 * 60


class _RedisLike(Protocol):
    def zadd(self, key: str, mapping: dict[str, float]) -> int: ...
    def zrem(self, key: str, *values: str) -> int: ...
    def zscore(self, key: str, value: str) -> float | None: ...
    def zrangebyscore(self, key: str, min: float, max: float) -> list[bytes]: ...
    def zremrangebyscore(self, key: str, min: float, max: float) -> int: ...
    def delete(self, key: str) -> int: ...
    def ping(self) -> bool: ...


# ZSCORE against a member that will never legitimately exist. is_healthy()
# uses this to force a real read of `self._key` — a wrong-type key raises
# here exactly as it would for any other zset op, but a healthy (or absent)
# key answers with None at negligible cost, unlike pulling the whole range.
_HEALTH_PROBE_MEMBER = "__run_registry_health_probe__"


def _is_wrongtype_error(exc: Exception) -> bool:
    """True when exc is redis's WRONGTYPE ResponseError — the signature of a
    legacy plain-SET key left behind by the pre-sorted-set implementation
    (ca3fb6cd changed the key's type without migrating the deployed key)."""
    try:
        from redis.exceptions import ResponseError
    except ImportError:
        return False
    return isinstance(exc, ResponseError) and "WRONGTYPE" in str(exc)


class RunRegistry:
    """Redis-backed freshness registry of currently-active factory run_ids.

    **Failure semantics (important for callers):**
    When Redis is unreachable, `register` and `unregister` silently no-op,
    `is_active` returns False, and `active_ids` returns an empty set.
    This is a *safe-read* contract — readers get "nothing active" rather
    than an exception. Callers that treat "not active" as "safe to destroy"
    (e.g. the orphan sweep) MUST detect a Redis-down condition separately
    and skip destruction rather than interpret the empty registry as
    authoritative. Use `is_healthy()` to probe the registry's backend.
    """

    def __init__(
        self,
        redis_client: _RedisLike | None,
        key: str = DEFAULT_KEY,
        stale_after_seconds: float = STALE_AFTER_SECONDS,
        clock=time.time,
    ) -> None:
        self._redis = redis_client
        self._key = key
        self._stale_after_seconds = stale_after_seconds
        self._clock = clock

    def register(self, run_id: str) -> None:
        """Mark run_id alive as of now. Calling this again renews an existing
        entry (same mechanism, same call) — that renewal is what keeps a live
        run's score fresh; see `_run_with_heartbeat`'s periodic renewal."""
        if not self._redis or not run_id:
            return
        try:
            self._recover_legacy_key_then(
                lambda: self._redis.zadd(self._key, {run_id: self._clock()})
            )
        except Exception:
            logger.warning("run registry: register failed", exc_info=True)

    def unregister(self, run_id: str) -> None:
        if not self._redis or not run_id:
            return
        try:
            self._recover_legacy_key_then(lambda: self._redis.zrem(self._key, run_id))
        except Exception:
            logger.warning("run registry: unregister failed", exc_info=True)

    def is_active(self, run_id: str) -> bool:
        """Return True if run_id is registered AND its last renewal is still
        within the staleness window.

        **Failure semantics:** Returns False when Redis is unreachable or
        run_id is empty. Callers that treat False as "safe to destroy" MUST
        verify `is_healthy()` first — a transient outage makes every run
        appear inactive.
        """
        if not self._redis or not run_id:
            return False
        try:
            score = self._recover_legacy_key_then(
                lambda: self._redis.zscore(self._key, run_id)
            )
        except Exception:
            logger.warning("run registry: is_active failed", exc_info=True)
            return False
        return score is not None and self._within_staleness_window(score)

    def active_ids(self) -> set[str]:
        """Return the set of run_ids renewed within the staleness window.

        **Failure semantics:** Returns an empty set when Redis is unreachable.
        An empty result is indistinguishable from "no active runs" unless the
        caller checks `is_healthy()` first. The orphan sweep MUST call
        `is_healthy()` before treating an empty result as authoritative —
        otherwise a Redis outage will cause every live sandbox to appear
        orphaned.
        """
        if not self._redis:
            return set()
        cutoff = self._clock() - self._stale_after_seconds
        try:
            raw = self._recover_legacy_key_then(lambda: self._read_fresh_run_ids(cutoff))
        except Exception:
            logger.warning("run registry: active_ids failed", exc_info=True)
            return set()
        return {x.decode() if isinstance(x, bytes) else str(x) for x in raw}

    def _read_fresh_run_ids(self, cutoff: float) -> list[bytes]:
        self._redis.zremrangebyscore(self._key, float("-inf"), cutoff)
        return self._redis.zrangebyscore(self._key, cutoff, float("inf"))

    def is_healthy(self) -> bool:
        """Return True if the registry can reach its backend AND actually
        read `self._key` — connectivity alone is not enough. A key left in
        the wrong type (e.g. a legacy plain SET, see module docstring) makes
        every real operation raise even though PING succeeds; reporting
        healthy in that state is exactly the "transient outage looks like no
        runs" failure this class's docstring warns against, so the read is
        mandatory, not optional.
        """
        if not self._redis:
            return False
        try:
            self._redis.ping()
            self._redis.zscore(self._key, _HEALTH_PROBE_MEMBER)
            return True
        except Exception:
            logger.warning("run registry: health check failed", exc_info=True)
            return False

    def _recover_legacy_key_then(self, operation):
        """Run a sorted-set `operation` against `self._key`; if it fails
        because the key still holds the legacy plain SET from before
        ca3fb6cd, delete the stale key once and retry. The key holds only
        ephemeral liveness state — nothing durable is lost, and every live
        run re-registers on its next 30s heartbeat — so a one-shot delete is
        safe. Retries at most once: a second failure (WRONGTYPE or anything
        else) propagates to the caller's own handler rather than looping.
        """
        try:
            return operation()
        except Exception as exc:
            if not _is_wrongtype_error(exc):
                raise
            logger.warning(
                "run registry: key %r is a legacy SET from before the sorted-set "
                "migration; deleting and retrying once", self._key, exc_info=True,
            )
            self._redis.delete(self._key)
            return operation()

    def _within_staleness_window(self, score: float) -> bool:
        return (self._clock() - score) <= self._stale_after_seconds


def default_registry() -> RunRegistry:
    """Return a RunRegistry backed by the factory's Redis (or a no-op if unreachable)."""
    url = os.environ.get("FACTORY_REDIS_URL")
    if not url:
        return RunRegistry(redis_client=None)
    try:
        import redis  # redis-py is already a factory dependency
        client = redis.Redis.from_url(url, socket_connect_timeout=2)
        client.ping()
        return RunRegistry(redis_client=client)
    except Exception:
        logger.warning("run registry: Redis unreachable; registry disabled", exc_info=True)
        return RunRegistry(redis_client=None)
