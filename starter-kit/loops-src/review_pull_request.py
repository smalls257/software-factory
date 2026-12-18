"""Review a pull request: review it, score its risk, then merge it or wait for approval."""

from __future__ import annotations

from factory_sdk.dsl import ALWAYS, action, agent, all_of, build_graph, gate, loop, when

VERSION = 6
TITLE = "Review a pull request"


@loop(
    name="review_pull_request",
    description=(
        "Review a pull request, score its risk, merge low-risk ones and wait for approval on the rest. "
        "Use when a pull request exists and needs a verdict. "
        "Do not use when code still has to be written; use build_feature."
    ),
)
def review_pull_request():
    reviewer = agent("pull_request_reviewer@3")
    verdict = action("post_review_verdict@1")
    classify = action("score_pull_request_risk@1")
    merge = action("merge_pull_request@3")
    approval = gate("wait_for_approval@1")
    help_request = action("ask_for_help@1")

    return build_graph(
        entry=reviewer.id,
        nodes=[reviewer, verdict, classify, merge, approval, help_request],
        edges=[
            (reviewer.id, verdict.id, when("error", "is_null")),
            (reviewer.id, help_request.id, when("error", "is_not_null")),
            (verdict.id, classify.id, all_of(when("error", "is_null"), when("review_passed", "eq", True))),
            (verdict.id, approval.id, all_of(when("error", "is_null"), when("review_passed", "neq", True))),
            (verdict.id, help_request.id, when("error", "is_not_null")),
            (classify.id, merge.id, all_of(when("error", "is_null"), when("pr_classification", "eq", "auto_merge"))),
            (classify.id, approval.id, all_of(when("error", "is_null"), when("pr_classification", "neq", "auto_merge"))),
            (classify.id, help_request.id, when("error", "is_not_null")),
            (merge.id, "END", all_of(when("error", "is_null"), when("pr_merged", "eq", True))),
            # A repository that requires a GitHub review leaves the pull request open for a person. That is an outcome, not a failure.
            (merge.id, "END", all_of(when("error", "is_null"), when("pr_outcome", "eq", "awaiting required human review"))),
            (merge.id, help_request.id, when("error", "is_not_null")),
            # A person's approval is permission to merge, not the merge itself.
            (approval.id, merge.id, all_of(when("error", "is_null"), when("gate_passed", "eq", True))),
            (approval.id, help_request.id, when("error", "is_not_null")),
            (help_request.id, "END", ALWAYS),
        ],
    ).outputs("review_passed", "review_summary", "pr_classification", "pr_merged", "pr_outcome")
