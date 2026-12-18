"""Commit node — stages, commits, and force-pushes the coder's working tree.

Violation prevented: Silent Fallback. A commit or push that fails, or finds nothing to commit,
must stop the run here with the real cause attached. Swallowing it and carrying on with no sha
would only surface later at pr.py as a misleading "no source changes" message.

The git mechanics live in factory/nodes/_shared.py:commit_and_push; this module only owns the
node-level contract: fail loudly.
"""

from __future__ import annotations

import logging
from typing import Any

from factory.action_descriptor import ActionDescriptor
from factory.github_app import get_installation_token
from factory.nodes.git_publish import commit_and_push
from factory.nodes.phase_timing import timed
from factory.observability import observe_span
from factory.state import FactoryState

logger = logging.getLogger(__name__)

ACTION = ActionDescriptor(
    name="commit_and_push",
    version=1,
    title="Commit and push",
    description=(
        "Stages every change in the workspace, commits it with a factory-tagged message and force-pushes the branch. Use when the coder has finished and the branch needs the work before a pull request opens. Do not use to open the pull request (open_pull_request does that)."
    ),
    node_type="action",
    entry="commit_and_push_node",
    reads=("workspace", "branch", "repo"),
    writes=("last_commit_sha", "error"),
    tags=("pipeline", "standard"),
    operation_summary="Stages all changes, commits with a [factory:commit] tagged message, and force-pushes. Fails loudly (sets error) on no changes or on a git/push failure. Writes last_commit_sha.",
)


def commit_and_push_node(state: FactoryState) -> dict[str, Any]:
    """Commit and push the working tree; fail loudly on no-op or git error."""
    with observe_span("commit_and_push", "tool"), timed("commit_and_push"):
        return _commit_impl(state)


def _commit_impl(state: FactoryState) -> dict[str, Any]:
    workspace = state["workspace"]
    branch = state["branch"]
    repo = state["repo"]

    try:
        token = get_installation_token()
    except Exception as exc:
        logger.error("commit_and_push: failed to get installation token: %s", exc)
        return {"error": f"GitHub App auth failed: {exc}"}

    try:
        # Coupling: pr.py:_has_factory_commits greps `git log` for the literal
        # `[factory:` prefix that commit_and_push writes into the commit
        # message. Changing the tag format on either side breaks that gate
        # silently — keep both ends of this in sync.
        sha = commit_and_push(
            workspace=workspace,
            branch=branch,
            container_id=state.get("container_id"),
            repo=repo,
            token=token,
            node_tag="commit_and_push",
            attempt=state.get("attempt", 1),
        )
    except Exception as exc:
        logger.error("commit_and_push: commit/push failed: %s", exc)
        return {"error": f"Commit/push failed: {exc}"}

    if sha is None:
        logger.error("commit_and_push: no changes to commit in workspace=%s", workspace)
        return {"error": "Nothing to commit — coder produced no source changes."}

    logger.info("commit_and_push: committed and pushed %s on branch=%s", sha, branch)
    return {"error": None, "last_commit_sha": sha}
