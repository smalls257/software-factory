"""Tests for make_publisher's handling of a broken-deployment Redis."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import factory.publisher as pub_module
from factory.cycle_checkpoint import make_publisher


def test_broken_redis_degrades_to_no_publisher_instead_of_raising(monkeypatch):
    monkeypatch.setenv("FACTORY_REDIS_URL", "redis://unreachable:6379")
    with patch.object(pub_module, "_REDIS_AVAILABLE", True), \
         patch.object(pub_module, "redis_lib", MagicMock(from_url=MagicMock(side_effect=ConnectionError("nope")))):
        publisher = make_publisher(run_id="r1", task_id="t1")
    assert publisher is None
