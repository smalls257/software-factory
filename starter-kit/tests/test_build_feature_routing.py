"""Walks the built build_feature loop with the platform's own router."""
import json
from pathlib import Path

import pytest

from factory.composition.closure_graph import build_graph_from_closure

KIT = Path(__file__).resolve().parents[1]
GRAPH = json.loads((KIT / "loops/build_feature.json").read_text())["graph"]
# A node with params is stored as {"ref": ..., "params": ...}; one without is just its ref.
REFS = [node["ref"] if isinstance(node, dict) else node for node in GRAPH["nodes"]]
STACKS = ("python", "typescript", "dotnet", "go")


def router():
    def node(ref):
        kind, rest = ref.split(":", 1)
        name, version = rest.split("@")
        # The platform pins `gate:` the same way: an action that pauses the run.
        config = {"suspends": True} if kind == "gate" else {}
        return {"id": ref, "kind": "action" if kind == "gate" else kind, "name": name, "version": int(version), "config": config}
    return build_graph_from_closure({**GRAPH, "nodes": [node(ref) for ref in REFS]})


def step(name, **state):
    """Where the loop goes after `name`, as a bare name."""
    source = next(ref for ref in REFS if ref.split(":")[1].split("@")[0] == name)
    return router().resolve_next(source, {"error": None, **state}).split(":")[-1].split("@")[0]


@pytest.mark.parametrize("stack", STACKS)
def test_each_stack_gets_its_own_check(stack):
    assert step("test_writer", stack=stack) == f"check_{stack}"


@pytest.mark.parametrize("stack", STACKS)
def test_a_check_routes_on_its_three_outcomes(stack):
    check = f"check_{stack}"
    assert step(check, check_outcome="passed") == "commit_and_push"
    assert step(check, check_outcome="failed", error="2 failed") == "request_rework"
    assert step(check, check_outcome="could_not_run", error="no npm") == "ask_for_help"


def test_rework_returns_to_the_coder_until_the_limit():
    assert step("request_rework") == "coder"
    assert step("request_rework", rework_target="code") == "coder"
    assert step("request_rework", error="rework limit reached") == "publish_failed_work"


def test_a_review_that_asks_only_for_tests_goes_to_the_test_writer():
    assert step("request_rework", rework_target="tests") == "test_writer"
    assert step("request_rework", rework_target="tests", error="rework limit reached") == "publish_failed_work"


def test_only_an_approving_review_moves_toward_the_merge():
    assert step("post_review_verdict", review_passed=True) == "score_pull_request_risk"
    assert step("post_review_verdict", review_passed=False) == "request_rework"
    assert step("post_review_verdict", review_passed=False, error="needs answers") == "ask_for_help"


def test_a_persons_approval_leads_to_the_merge():
    assert step("wait_for_approval", gate_passed=True) == "merge_pull_request"
    assert step("merge_pull_request", pr_merged=True) == "END"
    assert step("merge_pull_request", pr_merged=False, error="refused") == "ask_for_help"


def test_a_persons_rejection_goes_back_to_the_coder_with_the_reason():
    assert step("wait_for_approval", gate_passed=False, error="Gate rejected: the list never updates") == "request_rework"


def reachable(start, without):
    seen, stack = set(), [start]
    while stack:
        here = stack.pop()
        if here in seen or here in without:
            continue
        seen.add(here)
        stack += [e["target"] for e in GRAPH["edges"] if e["source"] == here]
    return seen


def test_no_path_opens_a_pull_request_without_a_check_or_merges_without_a_review():
    checks = {ref for ref in REFS if ref.startswith("action:check_")}
    verdict = {ref for ref in REFS if "post_review_verdict" in ref}
    entry = GRAPH["entry_node"]

    assert len(checks) == 4 and len(verdict) == 1
    assert not [ref for ref in reachable(entry, checks) if "open_pull_request" in ref]
    assert not [ref for ref in reachable(entry, verdict) if "merge_pull_request" in ref]
