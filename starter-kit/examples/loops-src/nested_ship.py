"""A loop that runs another loop as one step, then scores risk and merges."""

from __future__ import annotations

from factory_sdk.dsl import action, loop, loop_ref


@loop(name="nested_ship", description="Run single_pass@1 inside a parent loop that scores risk and merges")
def nested_ship():
    return loop.dag(
        loop_ref("single_pass@1"),
        action("score_pull_request_risk@1"),
        action("merge_pull_request@3"),
        on_error=action("publish_failed_work@1"),
    ).outputs("branch", "pr_url", "pr_number")
