"""Human approval gate: suspension is declared on the node, never polled for.

This catalog entry stays so pinned loops that name `wait_for_approval@1` still resolve. A
suspending gate pauses the cycle (`config.suspends`) and the orchestrator resumes it with the
decision; the cycle runner never executes this body. The earlier body polled the Redis stream
`factory:gate-events`, which nothing writes, so reaching it would block for an hour and then
report a rejection nobody made. Failing at start makes that misconfiguration visible at once.
"""

from __future__ import annotations

from factory.action_descriptor import ActionDescriptor
from factory.state import FactoryState

ACTION = ActionDescriptor(
    name="wait_for_approval",
    version=1,
    title="Wait for approval",
    description=(
        "Pauses the run until a person approves or rejects the pull request, or it is merged on GitHub. Use when a pull request needs human review before it can merge. Do not use for pull requests that scored low risk (merge_pull_request handles those)."
    ),
    node_type="gate",
    entry="wait_for_approval_node",
    reads=(),
    writes=("gate_passed", "pr_merged", "pr_merge_method", "error"),
    tags=("pipeline", "standard"),
    gate_policy="route_to_human",
    operation_summary="Polls Redis for a human approval signal with a configurable timeout. Passes when approved via dashboard or GitHub review.",
)


def wait_for_approval_node(state: FactoryState) -> dict:
    raise RuntimeError(
        "wait_for_approval was executed instead of suspended: declare the gate with "
        "config.suspends so the cycle pauses for the decision (nothing publishes to "
        "factory:gate-events, so polling can never be answered)"
    )
