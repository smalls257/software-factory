"""Every reference inside a built loop resolves inside this kit, at the version the kit declares."""
import json
import re

import pytest
from graph_walk import KIT_DIR, built_loops, node_ref

REF = re.compile(r"^(action|gate|agent|loop):([a-z0-9_]+)@(\d+)$")
SLOT_REF = re.compile(r"^([a-z0-9_]+)@(\d+)$")

# The "New" column of plan section 4.1, plus Wave 1 additions.
NEW_ACTION_NAMES = {
    "open_pull_request", "commit_and_push", "score_pull_request_risk", "merge_pull_request", "wait_for_approval",
    "publish_failed_work", "check_code_quality", "check_dotnet", "check_python", "check_typescript", "check_go",
    "confirm_stack", "request_rework", "post_review_verdict",
    "ask_for_help", "open_issue", "check_health_url", "start_github_workflow", "wait_for_github_workflow",
    "run_agents", "deploy_over_ssh", "rollback_over_ssh", "deploy_to_local_docker", "rollback_local_docker",
    "build_docker_image", "confirm_stack", "request_rework", "check_react", "check_vue",
}
# Retired names must never come back: the registry would revive them with a new meaning.
OLD_NAMES = {
    "pr", "commit", "classify_pr", "auto_merge", "human_gate", "escalate", "quality", "gate", "gate_dotnet",
    "gate_python", "gate_typescript", "gate_go", "raise_attention", "file_bug", "http_health_probe",
    "trigger_github_workflow", "poll_github_workflow", "dispatch_agent", "deploy_ssh_compose", "rollback_compose",
    "deploy_local_compose", "rollback_local_compose", "feature_pr", "pr_auto_review", "discovery_triage",
    "prod_observer", "aws_gated_cicd", "delivery_pipeline", "localhost_deploy", "ssh_deploy", "converge_quality",
    "standard-sdlc", "phased_sdlc", "intake", "tracer", "single_pass", "nested_ship", "sf-acceptance",
}
LOOPS = built_loops()
KIT = json.loads((KIT_DIR / "kit.json").read_text(encoding="utf-8"))


def graph_refs(loop: dict) -> list[tuple[str, str, int]]:
    """(kind, name, version) for every pinned node, including nodes inside phases."""
    graph = loop["graph"]
    nodes = [node_ref(n) for n in graph.get("nodes", [])]
    parsed = [REF.match(text) for text in nodes]
    assert all(parsed), f"unparseable node ref in {loop['name']}"
    return [(m.group(1), m.group(2), int(m.group(3))) for m in parsed]


def slot_loop_refs(loop: dict) -> list[tuple[str, int]]:
    slots = loop["params"] if isinstance(loop["params"], list) else []
    matches = [SLOT_REF.match(s["default"]) for s in slots if s.get("type") == "lifecycle_ref"]
    return [(m.group(1), int(m.group(2))) for m in matches if m]


def agent_file(name: str) -> dict:
    return json.loads((KIT_DIR / "agents" / f"{name}.json").read_text(encoding="utf-8"))


def test_the_kit_has_loops_with_refs():
    assert len(LOOPS) == 8
    assert sum(len(graph_refs(loop)) for loop in LOOPS.values()) > 20
    assert any(slot_loop_refs(loop) for loop in LOOPS.values())


@pytest.mark.parametrize("name", LOOPS)
def test_every_action_ref_is_a_renamed_action_at_the_declared_version(name):
    for kind, ref, version in graph_refs(LOOPS[name]):
        if kind in ("action", "gate"):
            assert ref in NEW_ACTION_NAMES, f"{name}: {ref} is not a renamed action"
            assert version == KIT["requires_actions"][ref], f"{name}: {ref}@{version} differs from kit.json"


@pytest.mark.parametrize("name", LOOPS)
def test_every_agent_ref_has_a_file_at_that_version(name):
    for kind, ref, version in graph_refs(LOOPS[name]):
        if kind == "agent":
            assert agent_file(ref)["version"] == version, f"{name}: agent {ref}@{version} has no matching file"


@pytest.mark.parametrize("name", LOOPS)
def test_every_loop_ref_has_a_file_at_that_version(name):
    loop_refs = [(r, v) for k, r, v in graph_refs(LOOPS[name]) if k == "loop"] + slot_loop_refs(LOOPS[name])
    for ref, version in loop_refs:
        assert ref in LOOPS and LOOPS[ref]["version"] == version, f"{name}: loop {ref}@{version} is missing"


@pytest.mark.parametrize("name", LOOPS)
def test_no_ref_uses_a_retired_name(name):
    loop = LOOPS[name]
    names = {r for _, r, _ in graph_refs(loop)} | {r for r, _ in slot_loop_refs(loop)} | {loop["name"]}
    assert not names & OLD_NAMES


def test_kit_json_lists_exactly_the_actions_the_loops_use():
    used = {r for loop in LOOPS.values() for k, r, _ in graph_refs(loop) if k in ("action", "gate")}
    assert used == set(KIT["requires_actions"])


def test_the_deliver_feature_phases_point_at_kit_loops():
    # Names only: that each ref resolves at the version its loop file declares is pinned for every loop above.
    phases = [name for name, _version in slot_loop_refs(LOOPS["deliver_feature"])]
    assert sorted(phases) == ["build_feature", "run_github_deploy", "triage_ticket", "watch_health"]


@pytest.mark.parametrize("name", LOOPS)
def test_waiting_for_a_person_is_written_as_a_gate(name):
    """`action:` runs the step instead of pausing the run, so nobody could ever answer it."""
    kinds = {kind for kind, ref, _ in graph_refs(LOOPS[name]) if ref == "wait_for_approval"}
    assert kinds <= {"gate"}, f"{name}: write gate(\"wait_for_approval@1\")"


def test_deliver_feature_does_not_deploy_a_pull_request_that_is_not_merged():
    deliver = built_loops()["deliver_feature"]
    gates = {p["id"]: p["gate_config"]["type"] for p in deliver["graph"]["phases"]}
    assert gates["build"] == "pull_request_merged"
    assert "pr_outcome" in deliver["outputs"]
