from factory.nodes.merge_preconditions import merge_refusal_reason


def test_a_run_with_no_pull_request_is_refused():
    assert "no pull request" in merge_refusal_reason({"pr_scored_head_sha": "abc"})


def test_a_run_with_no_scored_head_is_refused_so_an_unreviewed_push_cannot_ride_in():
    assert "scored head" in merge_refusal_reason({"pr_number": 3})


def test_a_scored_pull_request_may_proceed():
    assert merge_refusal_reason({"pr_number": 3, "pr_scored_head_sha": "abc"}) is None
