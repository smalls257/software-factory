"""Tests for the PipelineGraph Pydantic model."""

import pytest
from pydantic import ValidationError
from factory.pipeline.graph import EdgeDef, NodeDef, PipelineGraph


class TestNodeDef:
    def test_creates_work_node(self):
        node = NodeDef(id="coder", type="work")
        assert node.id == "coder"
        assert node.type == "work"
        assert node.label == "coder"
        assert node.metadata == {}

    def test_custom_label(self):
        node = NodeDef(id="test_writer", type="work", label="Tests")
        assert node.label == "Tests"

    def test_rejects_unknown_type(self):
        with pytest.raises(ValueError):
            NodeDef(id="x", type="unknown")

    def test_frozen(self):
        node = NodeDef(id="coder", type="work")
        with pytest.raises(ValidationError):
            node.id = "changed"

    def test_rejects_empty_id(self):
        with pytest.raises(ValueError):
            NodeDef(id="", type="work")


class TestEdgeDef:
    def test_creates_unconditional_edge(self):
        edge = EdgeDef(source="a", target="b")
        assert edge.source == "a"
        assert edge.target == "b"
        assert edge.condition is None
        assert edge.style == "default"

    def test_creates_conditional_edge(self):
        edge = EdgeDef(
            source="gate", target="pr",
            condition="passed", style="default",
            resolve=lambda s: bool(s.get("gate_passed")),
        )
        assert edge.condition == "passed"
        assert edge.resolve({"gate_passed": True}) is True
        assert edge.resolve({"gate_passed": False}) is False

    def test_unconditional_edge_always_resolves_true(self):
        edge = EdgeDef(source="a", target="b")
        assert edge.resolve({}) is True

    def test_rejects_unknown_style(self):
        with pytest.raises(ValueError):
            EdgeDef(source="a", target="b", style="sparkle")

    def test_end_target_allowed(self):
        edge = EdgeDef(source="a", target="END")
        assert edge.target == "END"

    def test_model_dump_excludes_resolve(self):
        edge = EdgeDef(source="a", target="b", resolve=lambda s: True)
        d = edge.model_dump()
        assert "resolve" not in d

    def test_rejects_empty_source(self):
        with pytest.raises(ValueError):
            EdgeDef(source="", target="b")

    def test_rejects_empty_target(self):
        with pytest.raises(ValueError):
            EdgeDef(source="a", target="")


class TestPipelineGraphValidation:
    def _minimal_graph(self, **overrides):
        """Two-node graph: a -> b (terminal). Override any field."""
        defaults = dict(
            entry="a",
            nodes=[NodeDef(id="a", type="work"), NodeDef(id="b", type="terminal")],
            edges=[EdgeDef(source="a", target="b")],
        )
        defaults.update(overrides)
        return PipelineGraph(**defaults)

    def test_valid_minimal_graph(self):
        g = self._minimal_graph()
        assert g.entry == "a"
        assert len(g.nodes) == 2
        assert len(g.edges) == 1

    def test_rejects_missing_entry_node(self):
        with pytest.raises(ValueError, match="Entry node 'z' is not a declared node"):
            self._minimal_graph(entry="z")

    def test_rejects_edge_to_undeclared_node(self):
        with pytest.raises(ValueError, match="Edge target 'ghost'"):
            self._minimal_graph(edges=[EdgeDef(source="a", target="ghost")])

    def test_rejects_edge_from_undeclared_node(self):
        with pytest.raises(ValueError, match="Edge source 'ghost'"):
            self._minimal_graph(edges=[EdgeDef(source="ghost", target="b")])

    def test_rejects_non_terminal_without_outbound_edges(self):
        with pytest.raises(ValueError, match="has no outbound edges"):
            PipelineGraph(
                entry="a",
                nodes=[
                    NodeDef(id="a", type="work"),
                    NodeDef(id="b", type="work"),  # not terminal, no edges out
                    NodeDef(id="c", type="terminal"),
                ],
                edges=[
                    EdgeDef(source="a", target="b"),
                    # b has no outbound edge — should fail
                ],
            )

    def test_rejects_orphan_nodes(self):
        with pytest.raises(ValueError, match="unreachable from entry"):
            PipelineGraph(
                entry="a",
                nodes=[
                    NodeDef(id="a", type="work"),
                    NodeDef(id="b", type="terminal"),
                    NodeDef(id="orphan", type="terminal"),
                ],
                edges=[EdgeDef(source="a", target="b")],
            )

    def test_allows_end_target(self):
        g = PipelineGraph(
            entry="a",
            nodes=[NodeDef(id="a", type="work")],
            edges=[EdgeDef(source="a", target="END")],
        )
        assert g.edges[0].target == "END"

    def test_frozen(self):
        g = self._minimal_graph()
        with pytest.raises(Exception):
            g.entry = "changed"

    def test_duplicate_node_ids_rejected(self):
        with pytest.raises(ValueError, match="Duplicate node"):
            PipelineGraph(
                entry="a",
                nodes=[
                    NodeDef(id="a", type="work"),
                    NodeDef(id="a", type="terminal"),
                ],
                edges=[EdgeDef(source="a", target="END")],
            )


class TestResolveNext:
    def _gate_graph(self):
        """Minimal graph with a decision node: gate -> pr (pass) or coder (fail)."""
        return PipelineGraph(
            entry="coder",
            nodes=[
                NodeDef(id="coder", type="work"),
                NodeDef(id="gate", type="decision"),
                NodeDef(id="pr", type="work"),
                NodeDef(id="escalate", type="terminal"),
            ],
            edges=[
                EdgeDef(source="coder", target="gate"),
                EdgeDef(
                    source="gate", target="pr",
                    condition="passed",
                    resolve=lambda s: bool(s.get("gate_passed")),
                ),
                EdgeDef(
                    source="gate", target="coder",
                    condition="failed, retries left",
                    style="retry",
                    resolve=lambda s: not s.get("gate_passed") and s.get("attempt", 1) <= 3,
                ),
                EdgeDef(
                    source="gate", target="escalate",
                    condition="failed, max retries",
                    style="escalation",
                    resolve=lambda s: not s.get("gate_passed") and s.get("attempt", 1) > 3,
                ),
                EdgeDef(source="pr", target="END"),
            ],
        )

    def test_follows_first_matching_edge(self):
        g = self._gate_graph()
        nxt = g.resolve_next("gate", {"gate_passed": True})
        assert nxt == "pr"

    def test_follows_retry_edge(self):
        g = self._gate_graph()
        nxt = g.resolve_next("gate", {"gate_passed": False, "attempt": 2})
        assert nxt == "coder"

    def test_follows_escalation_edge(self):
        g = self._gate_graph()
        nxt = g.resolve_next("gate", {"gate_passed": False, "attempt": 4})
        assert nxt == "escalate"

    def test_returns_end(self):
        g = self._gate_graph()
        nxt = g.resolve_next("pr", {})
        assert nxt == "END"

    def test_raises_when_no_edge_matches(self):
        """All resolvers return False — graph bug."""
        g = PipelineGraph(
            entry="a",
            nodes=[NodeDef(id="a", type="work"), NodeDef(id="b", type="terminal")],
            edges=[EdgeDef(source="a", target="b", resolve=lambda s: False)],
        )
        with pytest.raises(RuntimeError, match="No outbound edge resolved"):
            g.resolve_next("a", {})

    def test_raises_for_unknown_node(self):
        g = self._gate_graph()
        with pytest.raises(KeyError):
            g.resolve_next("nonexistent", {})


def test_nodedef_gate_policy_defaults_none():
    from factory.pipeline.graph import NodeDef
    node = NodeDef(id="g", type="gate")
    assert node.gate_policy is None


def test_nodedef_accepts_gate_policy():
    from factory.pipeline.graph import NodeDef
    from factory.gate_policy import GatePolicy
    node = NodeDef(id="g", type="work", gate_policy=GatePolicy.FAIL_CLOSED)
    assert node.gate_policy is GatePolicy.FAIL_CLOSED


def test_nodedef_coerces_gate_policy_string():
    from factory.pipeline.graph import NodeDef
    from factory.gate_policy import GatePolicy
    node = NodeDef(id="g", type="work", gate_policy="route_to_human")
    assert node.gate_policy is GatePolicy.ROUTE_TO_HUMAN
