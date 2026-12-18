"""Redis pruner XTRIMs run-scoped streams to the configured max length."""
from factory.retention.redis_streams import prune_redis_streams


class FakeRedis:
    """In-memory stand-in — records xtrim calls, fakes scan_iter + type."""

    def __init__(self, keys: list[bytes], type_map: dict[bytes, bytes], trim_return: int = 42):
        self._keys = keys
        self._type_map = type_map
        self._trim_return = trim_return
        self.xtrim_calls: list[tuple[str, dict]] = []

    def scan_iter(self, match: str):
        return iter(self._keys)

    def type(self, key):
        return self._type_map.get(key, b"string")

    def xtrim(self, key, **kwargs):
        self.xtrim_calls.append((key, kwargs))
        return self._trim_return


def test_prune_xtrims_each_matching_stream():
    keys = [b"factory:run:run-1:events", b"factory:run:run-2:events", b"unrelated:key"]
    type_map = {
        b"factory:run:run-1:events": b"stream",
        b"factory:run:run-2:events": b"stream",
        b"unrelated:key": b"string",
    }
    fake = FakeRedis(keys, type_map, trim_return=42)

    trimmed = prune_redis_streams(redis_client=fake, max_len=1000,
                                  match_pattern="factory:run:*:events")

    assert trimmed == 84
    assert fake.xtrim_calls == [
        ("factory:run:run-1:events", {"maxlen": 1000, "approximate": True}),
        ("factory:run:run-2:events", {"maxlen": 1000, "approximate": True}),
    ]


def test_prune_is_noop_when_no_client():
    assert prune_redis_streams(redis_client=None, max_len=1000,
                               match_pattern="factory:run:*:events") == 0


def test_prune_skips_non_stream_types():
    keys = [b"factory:run:run-1:events", b"factory:run:run-2:events"]
    type_map = {
        b"factory:run:run-1:events": b"stream",
        b"factory:run:run-2:events": b"string",
    }
    fake = FakeRedis(keys, type_map, trim_return=10)

    trimmed = prune_redis_streams(redis_client=fake, max_len=500,
                                  match_pattern="factory:run:*:events")

    assert trimmed == 10
    assert fake.xtrim_calls == [
        ("factory:run:run-1:events", {"maxlen": 500, "approximate": True}),
    ]
