"""Every shipped edge-graph loop routes every outcome somewhere, and failures end in a request for help.

Violation prevented: Silent Fallback at the graph level. An ungated edge lets a failed node flow onward,
and an unrouted check outcome stops the run with no signal.
"""
import pytest
from graph_walk import (
    action_name, asserts_failure, built_loops, edge_loops, edges_requiring_a_gate, is_sink_shaped,
    is_ungated, node_ref, outbound, reachable, requires, ungated_offenders,
)

LOOPS = edge_loops()
CHECK_OUTCOMES = ("passed", "failed", "could_not_run")
ALWAYS_TRUE = {"always": True}


def test_the_enumeration_is_not_vacuous():
    assert len(built_loops()) == 8
    assert len(LOOPS) == 7  # deliver_feature is a phase loop and has no edges


@pytest.mark.parametrize("name", LOOPS)
def test_no_edge_is_unconditionally_true(name):
    assert not ungated_offenders(LOOPS[name])


@pytest.mark.parametrize("name", LOOPS)
def test_terminal_edge_is_gated_too(name):
    terminal = [e for e in edges_requiring_a_gate(LOOPS[name]) if e["target"] == "END"]
    assert terminal and not any(is_ungated(e.get("condition")) for e in terminal)


@pytest.mark.parametrize("name", LOOPS)
def test_every_node_is_reachable_from_the_entry(name):
    graph = LOOPS[name]
    declared = {node_ref(n) for n in graph["nodes"]}
    assert declared == reachable(graph["edges"], graph["entry_node"]) - {"END"}


@pytest.mark.parametrize("name", LOOPS)
def test_every_node_that_can_fail_has_a_failure_edge(name):
    graph = LOOPS[name]
    for node in (node_ref(n) for n in graph["nodes"]):
        out = outbound(node, graph["edges"])
        if not is_sink_shaped(node, graph["edges"]):
            assert any(asserts_failure(e.get("condition")) for e in out), f"{name}: {node} has no failure edge"


@pytest.mark.parametrize("name", LOOPS)
def test_publish_failed_work_hands_off_to_ask_for_help(name):
    edges = LOOPS[name]["edges"]
    for edge in (e for e in edges if action_name(e["source"]) == "publish_failed_work"):
        assert action_name(edge["target"]) == "ask_for_help"


def test_a_loop_that_publishes_failed_work_has_that_hand_off():
    publishing = [n for n, g in LOOPS.items() if any(action_name(e["source"]) == "publish_failed_work" for e in g["edges"])]
    assert publishing == ["build_feature"]


def check_nodes():
    for name, graph in LOOPS.items():
        for node in (node_ref(n) for n in graph["nodes"]):
            if action_name(node).startswith("check_"):
                yield name, node


def test_the_loops_contain_check_nodes():
    assert {name for name, _ in check_nodes()} >= {"watch_health", "run_github_deploy"}


@pytest.mark.parametrize("name,node", list(check_nodes()))
def test_a_check_node_routes_all_three_outcomes(name, node):
    out = outbound(node, LOOPS[name]["edges"])
    for outcome in CHECK_OUTCOMES:
        assert any(requires(e["condition"], "check_outcome", outcome) for e in out), f"{name}: {node} drops {outcome}"


@pytest.mark.parametrize("name,node", list(check_nodes()))
def test_could_not_run_is_never_treated_as_a_pass(name, node):
    out = outbound(node, LOOPS[name]["edges"])
    unfinished = [e for e in out if requires(e["condition"], "check_outcome", "could_not_run")]
    assert unfinished and all(action_name(e["target"]) == "ask_for_help" for e in unfinished)


def start_is_reachable_without_approval(graph) -> bool:
    """Cut every edge that leaves the approval because it was granted; whatever still reaches the start skipped it."""
    edges, entry = graph["edges"], graph["entry_node"]
    granted = lambda e: action_name(e["source"]) == "wait_for_approval" and requires(e["condition"], "gate_passed", True)
    seen = reachable(edges, entry, skip=granted)
    return any(action_name(n) == "start_github_workflow" for n in seen)


def test_the_github_deploy_cannot_start_without_approval():
    graph = LOOPS["run_github_deploy"]
    assert action_name(graph["entry_node"]) == "wait_for_approval"
    assert not start_is_reachable_without_approval(graph)


def test_the_path_walk_catches_a_start_that_skips_approval():
    graph = LOOPS["run_github_deploy"]
    nodes = {node_ref(n): node_ref(n) for n in graph["nodes"]}
    approval = next(n for n in nodes if action_name(n) == "wait_for_approval")
    start = next(n for n in nodes if action_name(n) == "start_github_workflow")
    bypass = {"source": approval, "target": start, "condition": {"op": "is_null", "field": "error"}}
    assert start_is_reachable_without_approval({**graph, "edges": [*graph["edges"], bypass]})


def probe(*recovery_edges) -> dict:
    null, failed = {"op": "is_null", "field": "error"}, {"op": "is_not_null", "field": "error"}
    return {"entry_node": "action:build@1", "edges": [
        {"source": "action:build@1", "target": "action:deploy@1", "condition": null},
        {"source": "action:build@1", "target": "action:rollback@1", "condition": failed},
        {"source": "action:deploy@1", "target": "END", "condition": null},
        {"source": "action:deploy@1", "target": "action:rollback@1", "condition": failed},
        *recovery_edges]}


def link(source, target):
    return {"source": f"action:{source}@1", "target": target if target == "END" else f"action:{target}@1", "condition": ALWAYS_TRUE}


def test_a_recovery_branch_that_routes_onward_is_caught():
    graph = probe(link("rollback", "commit"), link("commit", "pr"), link("pr", "END"))
    assert any(e["source"] == "action:rollback@1" for e in ungated_offenders(graph))


@pytest.mark.parametrize("middle", [
    "agent:coder@2",  # an agent's retry clears error on success, and so do the other kinds
    "gate:wait_for_approval@1",
    "loop:build_feature@1",
    "action:commit_and_push@1",
])
def test_no_kind_of_node_may_route_onward_from_a_recovery_branch(middle):
    onward = [{"source": "action:rollback@1", "target": middle, "condition": ALWAYS_TRUE},
              {"source": middle, "target": "action:open_pull_request@1", "condition": ALWAYS_TRUE}]
    graph = probe(*onward, link("open_pull_request", "END"))
    assert any(e["source"] == "action:rollback@1" for e in ungated_offenders(graph))


def test_a_subgraph_the_entry_never_reaches_is_caught_beside_a_real_sink():
    graph = probe(link("rollback", "open_issue"), link("open_issue", "END"),
                  link("orphan", "open_pull_request"), link("open_pull_request", "END"))
    sources = {e["source"] for e in ungated_offenders(graph)}
    assert "action:orphan@1" in sources and "action:rollback@1" not in sources


def test_an_agent_that_ends_a_recovery_branch_is_still_caught():
    """Same shape as rollback -> open_issue -> END, but an agent's outcome is never a given."""
    graph = probe({"source": "action:rollback@1", "target": "agent:coder@2", "condition": ALWAYS_TRUE},
                  {"source": "agent:coder@2", "target": "END", "condition": ALWAYS_TRUE})
    assert "agent:coder@2" in {e["source"] for e in ungated_offenders(graph)}


def test_always_false_is_still_ungated():
    graph = probe({**link("rollback", "commit"), "condition": {"always": False}}, link("commit", "pr"), link("pr", "END"))
    assert any(e["source"] == "action:rollback@1" for e in ungated_offenders(graph))


def test_a_one_hop_recovery_sink_stays_exempt():
    graph = probe(link("rollback", "open_issue"), link("open_issue", "END"))
    assert ungated_offenders(graph) == []


def merge_nodes():
    for name, graph in LOOPS.items():
        for node in (node_ref(n) for n in graph["nodes"]):
            if action_name(node) == "merge_pull_request":
                yield name, node


def test_the_loops_contain_merge_nodes():
    assert {name for name, _ in merge_nodes()} == {"build_feature", "review_pull_request"}


@pytest.mark.parametrize("name,node", list(merge_nodes()))
def test_a_refused_merge_goes_to_a_person_not_to_the_end(name, node):
    # merge_pull_request reports a refusal as an error from version 2 on.
    edges = outbound(node, LOOPS[name]["edges"])
    to_end = [e for e in edges if e["target"] == "END"]
    refused = [e for e in edges if e["target"] != "END"]
    awaiting = "awaiting required human review"
    assert to_end and all(
        requires(e["condition"], "pr_merged", True) or requires(e["condition"], "pr_outcome", awaiting) for e in to_end
    )
    # Leaving the pull request open for a required review is an outcome the loop must route, not stall on.
    assert any(requires(e["condition"], "pr_outcome", awaiting) for e in to_end)
    assert [(e["target"], e["condition"]) for e in refused] == [
        ("action:ask_for_help@1", {"field": "error", "op": "is_not_null"})]
