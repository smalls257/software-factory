"""Linear single-pass loop: coder, commit, pull request."""

from __future__ import annotations

from factory_sdk.dsl import action, agent, loop


@loop(name="single_pass", description="Linear single-pass coder -> commit -> pull request")
def single_pass():
    return loop.dag(
        agent("coder@4"),
        action("commit_and_push@1"),
        action("open_pull_request@1"),
    ).outputs("branch", "pr_url", "pr_number")
