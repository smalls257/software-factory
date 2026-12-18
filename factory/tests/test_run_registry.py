"""Unit tests for the Redis-backed run registry.

The registry is a freshness claim, not a plain set: a run_id only counts as
active while it has been renewed (re-registered) within `stale_after_seconds`.
This is what lets `sweep_orphaned_sandboxes` reclaim a run whose TERMINATE
killed its activity before `unregister` could run — the plain-SET version
never forgot an entry, so a terminated run's container looked "active"
forever (task #40, defect A).
"""
from factory.run_registry import RunRegistry


# ── Stubs ─────────────────────────────────────────────────────────────────────

class FakeRedis:
    """In-memory Redis stub backing a sorted set keyed by run_id, scored by
    last-seen timestamp — mirrors the ZADD/ZSCORE/ZRANGEBYSCORE/ZREMRANGEBYSCORE
    surface RunRegistry now uses instead of SADD/SREM/SMEMBERS/SISMEMBER."""

    def __init__(self) -> None:
        self._zsets: dict[str, dict[str, float]] = {}

    def zadd(self, key: str, mapping: dict[str, float]) -> int:
        bucket = self._zsets.setdefault(key, {})
        added = sum(1 for member in mapping if member not in bucket)
        bucket.update(mapping)
        return added

    def zrem(self, key: str, *values: str) -> int:
        bucket = self._zsets.get(key, {})
        removed = sum(1 for v in values if v in bucket)
        for v in values:
            bucket.pop(v, None)
        return removed

    def zscore(self, key: str, value: str) -> float | None:
        return self._zsets.get(key, {}).get(value)

    def zrangebyscore(self, key: str, min: float, max: float) -> list[bytes]:
        bucket = self._zsets.get(key, {})
        return [m.encode() for m, s in bucket.items() if min <= s <= max]

    def zremrangebyscore(self, key: str, min: float, max: float) -> int:
        bucket = self._zsets.get(key, {})
        stale = [m for m, s in bucket.items() if min <= s <= max]
        for m in stale:
            del bucket[m]
        return len(stale)

    def ping(self) -> bool:
        return True


class LegacySetRedis:
    """Simulates a key that still holds the plain-SET data structure left by
    the pre-ca3fb6cd implementation. Every sorted-set method raises WRONGTYPE
    against that key until `delete` clears it — mirroring real Redis's
    behavior against a foreign key type — so tests can prove the one-shot
    delete-and-retry recovery without a live Redis server."""

    def __init__(self, key: str) -> None:
        self._legacy_key = key
        self._wrongtype_active = True
        self._inner = FakeRedis()

    def _raise_if_legacy(self, key: str) -> None:
        if key == self._legacy_key and self._wrongtype_active:
            from redis.exceptions import ResponseError
            raise ResponseError(
                "WRONGTYPE Operation against a key holding the wrong kind of value"
            )

    def delete(self, key: str) -> int:
        if key == self._legacy_key:
            self._wrongtype_active = False
            return 1
        return 0

    def zadd(self, key: str, mapping: dict[str, float]) -> int:
        self._raise_if_legacy(key)
        return self._inner.zadd(key, mapping)

    def zrem(self, key: str, *values: str) -> int:
        self._raise_if_legacy(key)
        return self._inner.zrem(key, *values)

    def zscore(self, key: str, value: str) -> float | None:
        self._raise_if_legacy(key)
        return self._inner.zscore(key, value)

    def zrangebyscore(self, key: str, min: float, max: float) -> list[bytes]:
        self._raise_if_legacy(key)
        return self._inner.zrangebyscore(key, min, max)

    def zremrangebyscore(self, key: str, min: float, max: float) -> int:
        self._raise_if_legacy(key)
        return self._inner.zremrangebyscore(key, min, max)

    def ping(self) -> bool:
        return True


class RaisingRedis:
    """Stub that raises on every call, used to exercise error-path fallbacks."""

    def zadd(self, *args, **kwargs): raise RuntimeError("redis down")
    def zrem(self, *args, **kwargs): raise RuntimeError("redis down")
    def zscore(self, *args, **kwargs): raise RuntimeError("redis down")
    def zrangebyscore(self, *args, **kwargs): raise RuntimeError("redis down")
    def zremrangebyscore(self, *args, **kwargs): raise RuntimeError("redis down")
    def ping(self, *args, **kwargs): raise RuntimeError("redis down")


class FakeClock:
    """Controllable clock so staleness tests never depend on wall-clock sleeps."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


# ── Happy-path tests ───────────────────────────────────────────────────────────

def test_register_adds_run_id_with_current_score():
    redis = FakeRedis()
    clock = FakeClock()
    reg = RunRegistry(redis_client=redis, key="factory:active_runs", clock=clock)
    reg.register("run-123")
    assert redis.zscore("factory:active_runs", "run-123") == clock.now


def test_unregister_removes_run_id_from_set():
    redis = FakeRedis()
    redis.zadd("factory:active_runs", {"run-123": 1_000_000.0})  # direct setup, not via SUT
    reg = RunRegistry(redis_client=redis, key="factory:active_runs")
    reg.unregister("run-123")
    assert redis.zscore("factory:active_runs", "run-123") is None


def test_is_active_returns_true_when_fresh():
    redis = FakeRedis()
    clock = FakeClock()
    redis.zadd("factory:active_runs", {"run-123": clock.now})
    reg = RunRegistry(redis_client=redis, key="factory:active_runs", clock=clock)
    assert reg.is_active("run-123") is True


def test_is_active_returns_false_when_absent():
    redis = FakeRedis()
    reg = RunRegistry(redis_client=redis, key="factory:active_runs")
    assert reg.is_active("missing") is False


def test_is_active_returns_false_when_stale():
    """A run_id last seen far outside the staleness window is treated as gone
    — this is the mechanism that reclaims a TERMINATE-killed run's entry."""
    redis = FakeRedis()
    clock = FakeClock(now=1_000_000.0)
    redis.zadd("factory:active_runs", {"run-dead": 1_000_000.0 - 3600})
    reg = RunRegistry(
        redis_client=redis, key="factory:active_runs", clock=clock, stale_after_seconds=900,
    )
    assert reg.is_active("run-dead") is False


def test_active_ids_returns_only_fresh_run_ids():
    redis = FakeRedis()
    clock = FakeClock(now=1_000_000.0)
    redis.zadd("factory:active_runs", {
        "run-fresh": 1_000_000.0 - 10,
        "run-stale": 1_000_000.0 - 3600,
    })
    reg = RunRegistry(
        redis_client=redis, key="factory:active_runs", clock=clock, stale_after_seconds=900,
    )
    assert reg.active_ids() == {"run-fresh"}


def test_register_renews_an_existing_entry():
    """Re-registering (the heartbeat renewal path) bumps the score so a live
    run never ages out while it keeps calling register."""
    redis = FakeRedis()
    clock = FakeClock(now=1_000_000.0)
    reg = RunRegistry(redis_client=redis, key="factory:active_runs", clock=clock)
    reg.register("run-123")
    clock.now += 600
    reg.register("run-123")
    assert redis.zscore("factory:active_runs", "run-123") == 1_000_600.0


def test_register_is_noop_when_redis_unavailable():
    """If redis_client is None the registry quietly no-ops (factory still runs)."""
    reg = RunRegistry(redis_client=None, key="factory:active_runs")
    reg.register("run-123")  # must not raise
    assert reg.active_ids() == set()


# ── Error-path tests ───────────────────────────────────────────────────────────

def test_register_swallows_redis_errors():
    reg = RunRegistry(redis_client=RaisingRedis(), key="factory:active_runs")
    reg.register("run-123")  # must not raise


def test_is_active_returns_false_on_redis_error():
    reg = RunRegistry(redis_client=RaisingRedis(), key="factory:active_runs")
    assert reg.is_active("run-123") is False


def test_active_ids_returns_empty_on_redis_error():
    reg = RunRegistry(redis_client=RaisingRedis(), key="factory:active_runs")
    assert reg.active_ids() == set()


def test_is_healthy_returns_false_when_redis_down():
    reg = RunRegistry(redis_client=RaisingRedis(), key="factory:active_runs")
    assert reg.is_healthy() is False


def test_is_healthy_returns_true_when_redis_responds():
    redis = FakeRedis()
    reg = RunRegistry(redis_client=redis, key="factory:active_runs")
    assert reg.is_healthy() is True


def test_is_healthy_returns_false_when_no_client():
    reg = RunRegistry(redis_client=None, key="factory:active_runs")
    assert reg.is_healthy() is False


# ── Legacy-key (WRONGTYPE) recovery tests ──────────────────────────────────────
# Commit ca3fb6cd moved the registry from a plain SET to a sorted set without
# migrating the existing production key. Every sorted-set op against that
# stale key raised WRONGTYPE, register() silently no-op'd, active_ids() came
# back empty, and the orphan sweep destroyed a live sandbox mid-run believing
# it was orphaned. These tests pin the one-shot delete-and-retry recovery.

def test_register_recovers_from_legacy_set_key():
    redis = LegacySetRedis(key="factory:active_runs")
    clock = FakeClock()
    reg = RunRegistry(redis_client=redis, key="factory:active_runs", clock=clock)

    reg.register("run-123")  # first call: WRONGTYPE -> delete -> retry

    assert redis._inner.zscore("factory:active_runs", "run-123") == clock.now


def test_active_ids_recovers_from_legacy_set_key():
    redis = LegacySetRedis(key="factory:active_runs")
    clock = FakeClock(now=1_000_000.0)
    reg = RunRegistry(redis_client=redis, key="factory:active_runs", clock=clock)

    first = reg.active_ids()  # WRONGTYPE -> delete -> retry -> empty (key was just cleared)
    reg.register("run-123")
    second = reg.active_ids()  # subsequent calls behave normally, no more WRONGTYPE

    assert first == set()
    assert second == {"run-123"}


def test_is_healthy_returns_false_while_key_is_wrong_type():
    """Before any recovering call has run, is_healthy() must not lie: the
    registry cannot actually read its key, so the sweep must not trust it."""
    redis = LegacySetRedis(key="factory:active_runs")
    reg = RunRegistry(redis_client=redis, key="factory:active_runs")

    assert reg.is_healthy() is False
