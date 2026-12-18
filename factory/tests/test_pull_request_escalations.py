from factory.nodes.pull_request_escalations import (
    human_review_for_invalid_policy, human_review_for_unreadable_pull_request,
)


def test_an_invalid_policy_routes_to_a_person_without_failing_the_node():
    patch = human_review_for_invalid_policy(ValueError("bad yaml"))
    assert patch["pr_classification"] == "needs_human_review" and "error" not in patch
    assert any("bad yaml" in reason for reason in patch["pr_risk_reasons"])


def test_a_pull_request_github_will_not_describe_fails_closed_to_a_person():
    patch = human_review_for_unreadable_pull_request(RuntimeError("HTTP 502"))
    assert patch["pr_classification"] == "needs_human_review"
    assert any("HTTP 502" in reason for reason in patch["pr_risk_reasons"])
