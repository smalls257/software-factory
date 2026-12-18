"""The worker builds a walkable graph from the closure a Studio-shaped loop cuts.

Violation prevented: Distributed Monolith. Context-service validates a loop at
publish with its own copy of the structure rules; this file holds the worker
side of that agreement. The closure fixture is checked against the registry's
real cut in context-service/tests/test_studio_loop_end_to_end.py.
"""
import json
from pathlib import Path

import pytest

from factory.composition.closure_graph import build_graph_from_closure
from factory.pipeline.graph import EdgeDef, NodeDef, PipelineGraph

CLOSURE = json.loads((Path(__file__).parent / "fixtures" / "studio_loop_closure.json").read_text())


def test_the_worker_builds_a_graph_from_a_studio_shaped_closure():
    graph = build_graph_from_closure(CLOSURE)

    assert graph.entry == CLOSURE["entry_node"]
    assert {n.id for n in graph.nodes} == {n["id"] for n in CLOSURE["nodes"]}
    assert len(graph.edges) == len(CLOSURE["edges"])


def _graph(nodes, edges, entry="a"):
    return PipelineGraph(
        entry=entry,
        nodes=[NodeDef(id=n, type="work") for n in nodes],
        edges=[EdgeDef(source=s, target=t, condition="x") for s, t in edges],
    )


# The same five faults context-service/tests/test_graph_structure.py refuses at
# publish. If the worker ever stops refusing one, that file's rule is stale.
@pytest.mark.parametrize("nodes, edges, entry", [
    (["a", "a"], [("a", "END")], "a"),
    (["a"], [("a", "END")], "ghost"),
    (["a"], [("a", "ghost")], "a"),
    (["a", "b"], [("a", "b")], "a"),
    (["a", "island"], [("a", "END"), ("island", "END")], "a"),
])
def test_the_worker_refuses_the_faults_publish_refuses(nodes, edges, entry):
    with pytest.raises(ValueError):
        _graph(nodes, edges, entry)
