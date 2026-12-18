"""Redis Streams event publisher.

Publishes run and node lifecycle events to the orchestrator's event bus. These
events are a run's live UI sensor, so their loss must never be silent.

FACTORY_REDIS_URL unset is a deliberate, supported mode: events are optional and
the publisher is a no-op. FACTORY_REDIS_URL set but unreachable (or the redis
package missing) is a broken deployment: the constructor raises rather than
degrade to the same no-op, because a silently disconnected publisher makes an
eventless run indistinguishable from a healthy one. Once connected, a mid-run
publish failure does not raise — a pipeline must not die over telemetry — but it
is counted in `self._dropped_events` and logged at ERROR.

Dropped-event accounting is deliberately NOT Redis-backed: incrementing a counter
in Redis shares fate with the connection whose `xadd` failure it exists to record.
Instead, `dropped_events` is a plain in-process integer accumulated across the
cycle session and reported on cycle completion.

Wire format matches RedisStreamsEventBus (C#):
  fields: type, run_id, payload (JSON), timestamp (ISO-8601)
  streams: factory:run-events, factory:node-events
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

try:
    import redis as redis_lib
    _REDIS_AVAILABLE = True
except ImportError:
    redis_lib = None  # type: ignore[assignment]
    _REDIS_AVAILABLE = False


def _without_credentials(url: str) -> str:
    """The URL carries the Redis password; logs and error messages must not."""
    parts = urlsplit(url)
    host = parts.hostname or "?"
    return f"{parts.scheme}://{host}" + (f":{parts.port}" if parts.port else "")


_RUN_STREAM = "factory:run-events"
_NODE_STREAM = "factory:node-events"


class RunPublisher:
    """Publishes gate and node events to Redis Streams."""

    def __init__(
        self,
        run_id: str,
        task_id: str | None = None,
        redis_url: str | None = None,
    ) -> None:
        self._run_id = run_id
        self._task_id = task_id
        self._dropped_events = 0
        self._client: Any = self._connect(redis_url or os.environ.get("FACTORY_REDIS_URL"))

    def _connect(self, url: str | None) -> Any:
        """Connect to Redis, or return None for the deliberate no-Redis mode."""
        if not url:
            logger.warning("Publisher: FACTORY_REDIS_URL not set — run events will not be published")
            return None
        if not _REDIS_AVAILABLE:
            raise RuntimeError(
                f"FACTORY_REDIS_URL is set to {_without_credentials(url)} but the redis package is not installed"
            )
        try:
            client = redis_lib.from_url(url, decode_responses=True)
            logger.info("Publisher connected to Redis at %s", _without_credentials(url))
            return client
        except Exception as exc:
            raise RuntimeError(
                f"FACTORY_REDIS_URL is set to {_without_credentials(url)} but the connection failed: {exc}"
            ) from exc

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    @property
    def dropped_events(self) -> int:
        """Events this instance's own publishes failed to write."""
        return self._dropped_events

    def gate_waiting(
        self,
        classification: str | None = None,
        risk_score: float = 0.0,
        risk_reasons: list | None = None,
        pr_url: str | None = None,
    ) -> None:
        self._publish(_RUN_STREAM, "run.gate_waiting", {
            "run_id": self._run_id,
            "task_id": self._task_id,
            "classification": classification,
            "risk_score": risk_score,
            "risk_reasons": risk_reasons or [],
            "pr_url": pr_url,
        })

    def node_started(
        self, node_name: str, *, node_type: str = "", attempt: int = 1
    ) -> None:
        self._publish(_NODE_STREAM, "node.started", {
            "run_id": self._run_id,
            "node": node_name,
            "node_type": node_type,
            "attempt": attempt,
        })

    def node_completed(
        self,
        node_name: str,
        *,
        next_node: str = "",
        edge_condition: str = "",
        edge_style: str = "",
    ) -> None:
        self._publish(_NODE_STREAM, "node.completed", {
            "run_id": self._run_id,
            "node": node_name,
            "next_node": next_node,
            "edge_condition": edge_condition,
            "edge_style": edge_style,
        })

    def _publish(self, stream: str, event_type: str, payload: dict) -> None:
        if self._client is None:
            return
        try:
            self._client.xadd(stream, {
                "type": event_type,
                "run_id": self._run_id,
                "payload": json.dumps(payload),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
        except Exception as exc:
            # Not raised: a run must not die over telemetry. Counted in-process
            # and logged at ERROR with no trailing return (FACTORY-ROOT-R010-PUBLISHER).
            self._dropped_events += 1
            logger.error(
                "Publisher dropped %s (run_id=%s, %d dropped this run): %s",
                event_type, self._run_id, self._dropped_events, exc,
            )
