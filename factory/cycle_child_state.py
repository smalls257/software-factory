"""What crosses the boundary between a loop and a loop nested inside it."""

from __future__ import annotations

from factory.cycle_checkpoint import declared_outputs
from factory.state import FactoryState, RunStatus

_INHERITED_FIELDS = (
    "workspace", "container_id", "repo", "branch", "provider_env",
    "task", "project_id", "task_id", "session_id", "otel_traceparent",
    "trace_id", "github_issue_number", "pr_url", "pr_number", "pr_merged",
    # The note that a rerun starts from saved work is set on the outer loop; the agents are in here.
    "feedback_reason",
)


def isolated_child_state(parent: FactoryState | dict) -> FactoryState:
    """Copy execution environment into a clean child state with scratch reset."""
    source = parent.model_dump() if isinstance(parent, FactoryState) else dict(parent)
    inherited = {k: source[k] for k in _INHERITED_FIELDS if k in source and source[k] is not None}
    inherited["error"] = None
    inherited["status"] = RunStatus.RUNNING
    return FactoryState(**inherited)


def project_parent_patch(child_state: FactoryState, output_names: list[str]) -> dict:
    # The workspace is shared, so a commit made inside the child is the parent's latest commit too.
    patch = declared_outputs(child_state, [*output_names, "last_commit_sha"])
    if child_state.error is not None:
        patch["error"] = child_state.error
    return patch
