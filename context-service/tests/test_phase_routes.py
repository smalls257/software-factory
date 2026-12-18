"""A phased loop must be pinned with the routes between its phases, or refused."""
import pytest

from src.core.phase_routes import UnroutablePhase, phase_edges
from src.core.pin_resolver import resolve_closure


def _phase(name, *loops, gate="all_tasks_completed", **extra):
    return {"id": name, "lifecycles": [{"ref": f"loop:{loop}@1"} for loop in loops],
            "gate_config": {"type": gate, "params": {}}, **extra}


def _next(edges, source, error):
    """The first edge the runner would take."""
    def holds(condition):
        return condition.get("always") or (condition["op"] == "is_null") == (error is None)
    return next(e["target"] for e in edges if e["source"] == source and holds(e["condition"]))


def test_a_finished_phase_leads_to_the_next_and_a_failed_one_stops_the_run():
    edges = phase_edges([_phase("build", "code", "review"), _phase("deploy", "ship", gate="deploy_healthy")])
    assert [_next(edges, f"loop:{n}@1", None) for n in ("code", "review", "ship")] == ["loop:review@1", "loop:ship@1", "END"]
    assert {_next(edges, f"loop:{n}@1", "broken") for n in ("code", "review", "ship")} == {"END"}


def test_an_always_done_phase_continues_after_a_failure():
    edges = phase_edges([_phase("look", "scan", gate="always_done"), _phase("build", "code")])
    assert _next(edges, "loop:scan@1", "broken") == "loop:code@1"


@pytest.mark.parametrize("phases, reason", [
    ([_phase("build", "code"), _phase("deploy", "ship", on_failure="build")], "returns to 'build'"),
    ([_phase("build", "code", gate="scripted")], "cannot check"),
    ([_phase("pause")], "no loop to run"),
    ([_phase("build", "code"), _phase("again", "code")], "only one phase"),
])
def test_what_the_runner_cannot_do_is_refused(phases, reason):
    with pytest.raises(UnroutablePhase, match=reason):
        phase_edges(phases)


def test_the_pin_carries_the_routes_and_the_parents_plain_defaults():
    child = {"graph": {"nodes": [{"ref": "action:confirm@1", "params": {"stack": "${stack}"}}], "edges": []}}
    definitions = {"loop:code@1": child, "loop:ship@1": child, "action:confirm@1": {"config": {}}}
    parent = {"id": "lv", "graph": {"phases": [_phase("build", "code"), _phase("deploy", "ship")]},
              "params": [{"name": "stack", "type": "enum", "default": "go"}]}

    def confirmed_stack(bound):
        closure = resolve_closure(parent, bound, fetch=lambda kind, name, version: definitions[f"{kind}:{name}@{version}"])
        assert _next(closure["edges"], "code", None) == "ship"
        return closure["nodes"][0]["closure"]["nodes"][0]["config"]["params"]["stack"]

    assert confirmed_stack({}) == "go"
    assert confirmed_stack({"stack": "python"}) == "python"


def _holds(condition, state):
    """The runner's reading of an edge condition, for the operators phase routes use."""
    if "and" in condition:
        return all(_holds(c, state) for c in condition["and"])
    value, op = state.get(condition["field"]), condition["op"]
    return {"is_null": value is None, "is_not_null": value is not None,
            "eq": value == condition.get("value"), "neq": value != condition.get("value")}[op]


def _take(edges, source, **state):
    return next(e["target"] for e in edges if e["source"] == source and _holds(e["condition"], state))


def test_a_merged_pull_request_leads_to_the_next_phase():
    edges = phase_edges([_phase("build", "code", gate="pull_request_merged"), _phase("deploy", "ship")])
    assert _take(edges, "loop:code@1", error=None, pr_merged=True) == "loop:ship@1"


def test_a_pull_request_left_open_for_a_person_ends_the_run_instead_of_deploying():
    edges = phase_edges([_phase("build", "code", gate="pull_request_merged"), _phase("deploy", "ship")])
    left_open = {"error": None, "pr_merged": False, "pr_outcome": "awaiting required human review"}
    assert _take(edges, "loop:code@1", **left_open) == "END"
    assert _take(edges, "loop:code@1", error=None) == "END"  # no merge reported is no merge


def test_a_failed_build_still_ends_the_run():
    edges = phase_edges([_phase("build", "code", gate="pull_request_merged"), _phase("deploy", "ship")])
    assert _take(edges, "loop:code@1", error="broken", pr_merged=True) == "END"


def test_the_other_gates_gain_no_extra_edge():
    edges = phase_edges([_phase("build", "code"), _phase("deploy", "ship")])
    assert [e["target"] for e in edges if e["source"] == "loop:code@1"] == ["loop:ship@1", "END"]
