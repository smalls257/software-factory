"""Shared test doubles for the factory test suite.

Use these instead of MagicMock for domain objects -- they record business
outcomes (events, calls) as plain data, so assertions verify what happened,
not how it happened.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class FakePublisher:
    """Records publisher events as a list of tuples for assertion."""
    events: list[tuple] = field(default_factory=list)
    is_connected: bool = True

    def node_started(self, node: str, *, node_type: str = "", attempt: int = 1):
        self.events.append(("node_started", node, node_type, attempt))

    def node_completed(
        self,
        node: str,
        *,
        next_node: str = "",
        edge_condition: str = "",
        edge_style: str = "",
    ):
        self.events.append(("node_completed", node, next_node, edge_condition, edge_style))

    def gate_waiting(self, **kwargs):
        self.events.append(("gate_waiting", kwargs))
