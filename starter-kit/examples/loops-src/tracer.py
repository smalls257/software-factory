"""The smallest loop that reaches a pull request: code, commit, open the pull request."""

from __future__ import annotations

from factory_sdk import action, agent, loop


@loop(name="tracer", description="Smallest loop that reaches a pull request")
def tracer():
    return loop.dag(
        agent("coder@4"),
        action("commit_and_push@1"),
        action("open_pull_request@1"),
    )
