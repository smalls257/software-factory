"""Tests for RunPublisher."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

import factory.publisher as pub_module
from factory.publisher import RunPublisher


def make_publisher(run_id: str = "run-abc", task_id: str = "task-xyz") -> tuple[RunPublisher, MagicMock]:
    """Return a publisher wired to a mock Redis client."""
    mock_client = MagicMock()
    with patch.object(pub_module, "_REDIS_AVAILABLE", True), \
         patch.object(pub_module, "redis_lib") as mock_redis:
        mock_redis.from_url.return_value = mock_client
        publisher = RunPublisher(run_id=run_id, task_id=task_id, redis_url="redis://localhost:6379")
    return publisher, mock_client


def last_xadd(mock_client: MagicMock) -> tuple[str, dict]:
    """Return (stream, fields) from the most recent xadd call."""
    args = mock_client.xadd.call_args.args
    return args[0], args[1]


class TestConnection:
    def test_not_connected_without_redis_url(self, monkeypatch):
        monkeypatch.delenv("FACTORY_REDIS_URL", raising=False)
        publisher = RunPublisher(run_id="r1")
        assert not publisher.is_connected

    def test_configured_url_raises_when_redis_package_missing(self):
        with patch.object(pub_module, "_REDIS_AVAILABLE", False):
            with pytest.raises(RuntimeError, match="FACTORY_REDIS_URL"):
                RunPublisher(run_id="r1", redis_url="redis://localhost:6379")

    def test_connected_with_valid_url(self):
        publisher, _ = make_publisher()
        assert publisher.is_connected

    def test_configured_but_unreachable_redis_raises(self):
        with patch.object(pub_module, "_REDIS_AVAILABLE", True), \
             patch.object(pub_module, "redis_lib") as mock_redis:
            mock_redis.from_url.side_effect = Exception("connection refused")
            with pytest.raises(RuntimeError, match="FACTORY_REDIS_URL"):
                RunPublisher(run_id="r1", redis_url="redis://localhost:6379")


class TestRedisPasswordNeverReachesLogsOrErrors:
    URL = "redis://:s3cr3t-pw@redis:6379"

    def test_connect_log_omits_the_password(self, caplog):
        caplog.set_level("INFO", logger="factory.publisher")
        with patch.object(pub_module, "_REDIS_AVAILABLE", True), patch.object(pub_module, "redis_lib"):
            RunPublisher(run_id="r1", redis_url=self.URL)
        assert "s3cr3t-pw" not in caplog.text
        assert "redis:6379" in caplog.text

    def test_connection_failure_message_omits_the_password(self):
        with patch.object(pub_module, "_REDIS_AVAILABLE", True), patch.object(pub_module, "redis_lib") as mock_redis:
            mock_redis.from_url.side_effect = Exception("connection refused")
            with pytest.raises(RuntimeError) as raised:
                RunPublisher(run_id="r1", redis_url=self.URL)
        assert "s3cr3t-pw" not in str(raised.value)

    def test_missing_package_message_omits_the_password(self):
        with patch.object(pub_module, "_REDIS_AVAILABLE", False):
            with pytest.raises(RuntimeError) as raised:
                RunPublisher(run_id="r1", redis_url=self.URL)
        assert "s3cr3t-pw" not in str(raised.value)


class TestGateWaiting:
    def test_publishes_to_run_stream(self):
        publisher, client = make_publisher(run_id="run-123", task_id="task-456")
        publisher.gate_waiting(
            classification="needs_human_review",
            risk_score=0.75,
            risk_reasons=["auth change"],
            pr_url="https://github.com/org/repo/pull/42",
        )
        stream, fields = last_xadd(client)
        assert stream == "factory:run-events"
        assert fields["type"] == "run.gate_waiting"
        assert fields["run_id"] == "run-123"
        payload = json.loads(fields["payload"])
        assert payload["run_id"] == "run-123"
        assert payload["task_id"] == "task-456"
        assert payload["classification"] == "needs_human_review"
        assert payload["risk_score"] == 0.75
        assert payload["risk_reasons"] == ["auth change"]
        assert payload["pr_url"] == "https://github.com/org/repo/pull/42"

    def test_no_op_when_not_connected(self, monkeypatch):
        monkeypatch.delenv("FACTORY_REDIS_URL", raising=False)
        publisher = RunPublisher(run_id="r1")
        publisher.gate_waiting()  # must not raise


class TestNodeEvents:
    def test_node_started_publishes_to_node_stream(self):
        publisher, client = make_publisher()
        publisher.node_started("coder")
        stream, _ = last_xadd(client)
        assert stream == "factory:node-events"

    def test_node_started_event_type(self):
        publisher, client = make_publisher()
        publisher.node_started("coder")
        _, fields = last_xadd(client)
        assert fields["type"] == "node.started"

    def test_node_completed_event_type(self):
        publisher, client = make_publisher()
        publisher.node_completed("reviewer")
        _, fields = last_xadd(client)
        assert fields["type"] == "node.completed"

    def test_node_name_in_payload(self):
        publisher, client = make_publisher()
        publisher.node_started("test_writer")
        _, fields = last_xadd(client)
        payload = json.loads(fields["payload"])
        assert payload["node"] == "test_writer"


class TestErrorHandling:
    def test_xadd_exception_does_not_propagate(self):
        publisher, client = make_publisher()
        client.xadd.side_effect = Exception("Redis unavailable")
        publisher.node_started("coder")  # must not raise


def test_an_unreachable_configured_redis_fails_loud(monkeypatch):
    def explode(*_a, **_kw):
        raise ConnectionError("nope")

    monkeypatch.setattr(pub_module, "redis_lib", MagicMock(from_url=explode))
    monkeypatch.setattr(pub_module, "_REDIS_AVAILABLE", True)
    with pytest.raises(RuntimeError, match="FACTORY_REDIS_URL"):
        RunPublisher(run_id="r1", redis_url="redis://unreachable:6379")


def test_no_redis_configured_is_a_supported_mode(monkeypatch):
    monkeypatch.delenv("FACTORY_REDIS_URL", raising=False)
    publisher = RunPublisher(run_id="r1")
    assert not publisher.is_connected
    assert publisher.dropped_events == 0


def test_a_failed_publish_is_counted_not_swallowed(monkeypatch, caplog):
    class FailingClient:
        def xadd(self, *_a, **_kw):
            raise ConnectionError("stream gone")

    monkeypatch.setattr(pub_module, "redis_lib", MagicMock(from_url=lambda *_a, **_kw: FailingClient()))
    monkeypatch.setattr(pub_module, "_REDIS_AVAILABLE", True)
    publisher = RunPublisher(run_id="r1", redis_url="redis://x:6379")

    with caplog.at_level("ERROR"):
        publisher.node_started("coder")
        publisher.node_completed("coder")

    assert publisher.dropped_events == 2
    assert any("dropped this run" in r.message for r in caplog.records)
