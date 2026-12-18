"""Stage, commit and force-push an agent branch from inside the sandbox.

Prevents a Silent Fallback: each git step is checked, so a rejected push is an
error carrying the (token-redacted) git output, never a logged success.
"""

from __future__ import annotations

import logging

from factory.github_identity import commit_identity_args
from factory.nodes._shared import run_in_sandbox

logger = logging.getLogger(__name__)




def commit_and_push(
    workspace: str,
    branch: str,
    container_id: str | None,
    repo: str,
    token: str,
    node_tag: str,
    attempt: int = 1,
) -> str | None:
    """Stage all changes, commit with a factory-tagged message, and force-push.

    Returns the new commit SHA, or None if there were no changes to commit.
    Force-push is intentional — rewind replaces history on agent branches.
    """
    git_safe = ["git", "-c", f"safe.directory={workspace}", "-c", "credential.helper="]

    def git(step: str, *args: str) -> str:
        # Each step is checked: unchecked, a rejected push still logged "Committed and pushed".
        result = run_in_sandbox([*git_safe, *args], workspace, container_id=container_id)
        if result.returncode != 0:
            said = (result.stderr.strip() or result.stdout.strip()).replace(token, "***")[:500]
            raise RuntimeError(f"git {step} failed (exit {result.returncode}): {said}")
        return result.stdout

    git("add", "add", "-A")
    if not git("status", "status", "--porcelain").strip():
        logger.info("[%s] No changes to commit", node_tag)
        return None

    attempt_suffix = f" attempt {attempt}" if attempt > 1 else ""
    git("commit", *commit_identity_args(), "commit", "-m", f"[factory:{node_tag}]{attempt_suffix}")
    sha = git("rev-parse", "rev-parse", "HEAD").strip()
    git("push", "push", "--force", "-u", f"https://x-access-token:{token}@github.com/{repo}.git", branch)
    logger.info("[%s] Committed and pushed: %s", node_tag, sha)
    return sha
