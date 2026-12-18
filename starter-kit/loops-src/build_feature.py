"""Build a feature: code it, test it, check it, open a pull request, review it, then merge it."""

from __future__ import annotations

from factory_sdk.dsl import ALWAYS, action, agent, all_of, build_graph, gate, loop, when

VERSION = 8
TITLE = "Build a feature"

# The stack setting each check serves. A stack with no entry here cannot be verified, so it goes to a person.
CHECK_BY_STACK = {
    "python": "check_python@1",
    "typescript": "check_typescript@1",
    "dotnet": "check_dotnet@1",
    "go": "check_go@1",
}


# Above the loop because @loop builds the graph while this module is still loading.
def _check_edges(tests, checks, commit, rework, help_request) -> list:
    edges = []
    for name, check in checks.items():
        edges += [
            (tests.id, check.id, all_of(when("error", "is_null"), when("stack", "eq", name))),
            (check.id, commit.id, all_of(when("check_outcome", "eq", "passed"), when("error", "is_null"))),
            (check.id, rework.id, all_of(when("check_outcome", "eq", "failed"), when("error", "is_not_null"))),
            # The coder cannot fix a missing tool, so this never spends a rework attempt.
            (check.id, help_request.id, all_of(when("check_outcome", "eq", "could_not_run"), when("error", "is_not_null"))),
        ]
    return edges


@loop(
    name="build_feature",
    description=(
        "Code a change with tests, check it, open a pull request, have it reviewed, then merge it or wait for approval. "
        "Failed checks and rejected reviews go back to the coder, or to the test writer when only tests are wanted, at most twice. "
        "Use when a task needs code written and a pull request opened; the run needs a stack setting. "
        "Do not use when the pull request already exists; use review_pull_request."
    ),
)
def build_feature():
    stack = action("confirm_stack@1", params={"stack": "${stack}"})
    coder = agent("coder@6")
    tests = agent("test_writer@6")
    checks = {name: action(ref) for name, ref in CHECK_BY_STACK.items()}
    rework = action("request_rework@3", params={"max_reworks": 2})
    commit = action("commit_and_push@1")
    pr = action("open_pull_request@1")
    reviewer = agent("pull_request_reviewer@3")
    verdict = action("post_review_verdict@1")
    classify = action("score_pull_request_risk@1")
    approval = gate("wait_for_approval@1")
    merge = action("merge_pull_request@3")
    failed_work = action("publish_failed_work@1")
    help_request = action("ask_for_help@1")

    return build_graph(
        entry=stack.id,
        nodes=[
            stack, coder, tests, *checks.values(), rework, commit, pr, reviewer, verdict,
            classify, approval, merge, failed_work, help_request,
        ],
        edges=[
            (stack.id, coder.id, when("error", "is_null")),
            (stack.id, help_request.id, when("error", "is_not_null")),
            (coder.id, tests.id, when("error", "is_null")),
            (coder.id, failed_work.id, when("error", "is_not_null")),
            (tests.id, failed_work.id, when("error", "is_not_null")),
            *_check_edges(tests, checks, commit, rework, help_request),
            # A review that only asks for tests would send the coder, who may not edit tests, to a dead end.
            (rework.id, tests.id, all_of(when("error", "is_null"), when("rework_target", "eq", "tests"))),
            (rework.id, coder.id, all_of(when("error", "is_null"), when("rework_target", "neq", "tests"))),
            (rework.id, failed_work.id, when("error", "is_not_null")),
            (commit.id, pr.id, when("error", "is_null")),
            (commit.id, failed_work.id, when("error", "is_not_null")),
            (pr.id, reviewer.id, when("error", "is_null")),
            (pr.id, failed_work.id, when("error", "is_not_null")),
            (reviewer.id, verdict.id, when("error", "is_null")),
            (reviewer.id, help_request.id, when("error", "is_not_null")),
            (verdict.id, classify.id, all_of(when("error", "is_null"), when("review_passed", "eq", True))),
            (verdict.id, rework.id, all_of(when("error", "is_null"), when("review_passed", "neq", True))),
            (verdict.id, help_request.id, when("error", "is_not_null")),
            (classify.id, merge.id, all_of(when("error", "is_null"), when("pr_classification", "eq", "auto_merge"))),
            (classify.id, approval.id, all_of(when("error", "is_null"), when("pr_classification", "neq", "auto_merge"))),
            (classify.id, help_request.id, when("error", "is_not_null")),
            # A person's approval is permission to merge, not the merge itself.
            (approval.id, merge.id, all_of(when("error", "is_null"), when("gate_passed", "eq", True))),
            # A rejection carries the person's reason, so the coder gets another try with it.
            (approval.id, rework.id, when("error", "is_not_null")),
            (merge.id, "END", all_of(when("error", "is_null"), when("pr_merged", "eq", True))),
            # A repository that requires a GitHub review leaves the pull request open for a person. That is an outcome, not a failure.
            (merge.id, "END", all_of(when("error", "is_null"), when("pr_outcome", "eq", "awaiting required human review"))),
            # A merge GitHub refuses (branch protection, conflicts) is an error from version 2 on.
            (merge.id, help_request.id, when("error", "is_not_null")),
            (failed_work.id, help_request.id, ALWAYS),
            (help_request.id, "END", ALWAYS),
        ],
    ).outputs("branch", "pr_url", "pr_number", "review_passed", "pr_classification", "pr_merged", "pr_outcome")
