"""validate_structure: the one rule set publish and validate share with the worker's graph build."""
import pytest

from src.core.graph_structure import count_nodes, validate_structure
from src.core.pin_resolver import MalformedGraph

OK = {"field": "error", "op": "is_null"}
FAIL = {"field": "error", "op": "is_not_null"}


def _graph(nodes, edges, entry=None):
    graph = {"nodes": nodes, "edges": edges}
    return {**graph, "entry_node": entry} if entry else graph


def _edge(source, target, condition=None):
    return {"source": source, "target": target, **({"condition": condition} if condition else {})}


def test_a_sound_graph_passes():
    graph = _graph(["a", "b"], [_edge("a", "b", OK), _edge("a", "END", FAIL), _edge("b", "END")])
    assert validate_structure(graph) is None


def test_pair_form_edges_pass():
    assert validate_structure(_graph(["a", "b"], [["a", "b"], ["b", "END"]])) is None


def test_duplicate_node_ids_are_refused():
    with pytest.raises(MalformedGraph, match="duplicate node id 'a'"):
        validate_structure(_graph(["a", "a"], [["a", "END"]]))


def test_an_entry_that_is_not_a_node_is_refused():
    with pytest.raises(MalformedGraph, match="entry node 'ghost'"):
        validate_structure(_graph(["a"], [["a", "END"]], entry="ghost"))


def test_an_entry_may_be_the_bare_name_of_a_ref_node():
    assert validate_structure(_graph(["agent:coder@1"], [["agent:coder@1", "END"]], entry="coder")) is None


def test_an_edge_to_an_undeclared_node_is_refused():
    with pytest.raises(MalformedGraph, match="edge target 'ghost'"):
        validate_structure(_graph(["a"], [["a", "ghost"]]))


def test_an_edge_from_an_undeclared_node_is_refused():
    with pytest.raises(MalformedGraph, match="edge source 'ghost'"):
        validate_structure(_graph(["a"], [["a", "END"], ["ghost", "a"]]))


def test_a_node_with_no_outbound_edge_is_refused():
    with pytest.raises(MalformedGraph, match="node 'b' has no outbound edge"):
        validate_structure(_graph(["a", "b"], [["a", "b"]]))


def test_a_node_the_entry_cannot_reach_is_refused():
    graph = _graph(["a", "island"], [["a", "END"], ["island", "END"]])
    with pytest.raises(MalformedGraph, match="unreachable.*island"):
        validate_structure(graph)


def test_a_success_edge_with_no_error_route_is_refused():
    with pytest.raises(MalformedGraph, match="no error route"):
        validate_structure(_graph(["a"], [_edge("a", "END", OK)]))


def test_a_success_edge_nested_in_and_still_needs_an_error_route():
    both = {"and": [OK, {"field": "gate_passed", "op": "eq", "value": True}]}
    with pytest.raises(MalformedGraph, match="no error route"):
        validate_structure(_graph(["a"], [_edge("a", "END", both)]))


def test_an_unconditional_edge_counts_as_an_error_route():
    graph = _graph(["a"], [_edge("a", "END", OK), _edge("a", "END")])
    assert validate_structure(graph) is None


def test_a_graph_naming_no_nodes_is_left_to_the_other_gates():
    assert validate_structure({}) is None


def test_phased_graphs_are_checked_through_their_derived_edges():
    graph = {"phases": [{"id": "p", "lifecycles": [{"ref": "loop:a@1"}]}]}
    assert validate_structure(graph) is None
    assert count_nodes(graph) == 1


def test_an_unroutable_phase_surfaces_as_a_malformed_graph():
    graph = {"phases": [{"id": "p", "on_failure": "q", "lifecycles": ["loop:a@1"]}]}
    with pytest.raises(MalformedGraph, match="on_failure"):
        validate_structure(graph)
