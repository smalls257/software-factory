"""Workspace preparation and sandbox env assembly."""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
from typing import Callable

from factory.cycle_provider_env import NonRetryableCycleError
from factory.github_app import get_installation_token
from factory.state import FactoryState

logger = logging.getLogger(__name__)


# Unverified against live GitHub: the live check confirms this set is enough for clone, push and PR.
SANDBOX_TOKEN_PERMISSIONS = {"contents": "write", "metadata": "read", "pull_requests": "write"}
SAVED_WORK = "saved_work"
SAVED_WORK_NOTE = (
    "An earlier run of this task saved unfinished work. It is already in the working tree, not "
    "committed. Read it with `git status --short` and `git diff HEAD`, then fix and finish it "
    "instead of starting again."
)


def prepare_branch(
    workspace: str, branch: str, continue_from: str | None = None, *, container_id: str | None = None,
) -> None:
    """Start the agent branch from main, or from the commit this run already pushed.

    Every step must succeed: an unchecked failure here left the run on main, so the commit step
    later pushed a branch that did not exist and the pull request failed with a bare 422.
    """
    git = _git_in(workspace, container_id)
    if continue_from:
        # Falling back to main here would hand the remaining steps a tree without the run's own work.
        _require(git("checkout", "-B", branch, continue_from), f"cannot continue {branch} from {continue_from}")
        return

    _require(git("checkout", "main"), "cannot check out main")
    _require(git("pull", "--ff-only", "origin", "main"), "cannot bring main up to date")
    _require(git("checkout", "-B", branch, "main"), f"cannot start {branch} from main")


def restore_saved_work(workspace: str, branch: str, *, container_id: str | None = None) -> None:
    """Put the work an earlier run pushed into the tree, uncommitted.

    The agents and the commit step look for changes in the working tree. Left as commits, finished
    work would read as "nothing to commit" and fail the run.
    """
    git = _git_in(workspace, container_id)
    saved = f"origin/{branch}"
    if git("rev-parse", "--verify", "--quiet", saved).returncode != 0:
        raise RuntimeError(f"no saved work to continue: {branch} is not on the remote. Rerun from main instead.")
    _require(git("checkout", "-B", branch, saved), f"cannot check out the saved work on {branch}")
    base = _require(git("merge-base", "HEAD", "origin/main"), f"{branch} shares no history with main")
    _require(git("reset", "--mixed", base), f"cannot restore the saved work on {branch}")


def _git_in(workspace: str, container_id: str | None = None) -> Callable[..., subprocess.CompletedProcess[str]]:
    """Git against the run's clone, run as the user that owns it.

    In a sandbox the clone belongs to the sandbox's user; the worker's isolation user cannot write
    its .git on a Linux host, so the commands run inside the sandbox, as the commit step's do.
    """
    if container_id:
        from factory.agent_workspace import CONTAINER_WORKSPACE, exec_in_sandbox

        return lambda *args: exec_in_sandbox(container_id, ["git", *args], cwd=CONTAINER_WORKSPACE)

    from factory.isolation import get_isolation

    isolation = get_isolation()

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        wrapped = isolation.wrap_command(["git", "-c", f"safe.directory={workspace}", *args])
        # Override HOME so git does not read host user config under agent isolation.
        env = {**os.environ, "HOME": os.path.dirname(workspace)}
        return subprocess.run(wrapped, capture_output=True, text=True, cwd=workspace, env=env)

    return git


def _require(result: subprocess.CompletedProcess[str], failure: str) -> str:
    if result.returncode != 0:
        raise RuntimeError(f"{failure}: {result.stderr.strip()}")
    return result.stdout.strip()


_SANDBOX_ENV_KEYS = (
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_BASE_URL",
    "LANGFUSE_HOST",
    "GITHUB_APP_ID",
    "GITHUB_APP_INSTALLATION_ID",
    "GITHUB_APP_PRIVATE_KEY_PATH",
    "FACTORY_CLONE_FILTER",
)


def collect_sandbox_env(repo: str | None = None) -> dict[str, str]:
    """Gather credentials and sandbox config for the sandbox container.

    GITHUB_TOKEN is minted per run from the GitHub App so the sandbox always
    operates under the bot identity rather than inheriting host tokens.
    The worker's own ambient vendor keys and its Langfuse secret are not copied: one container serves
    every agent of the run, so anything in its env is readable by all of them. What the caller adds
    on top (the run's resolved provider env and loop-declared secrets, see sandbox_secret_env) IS
    readable by the agent, because the model client runs inside; that residual is why the sandbox
    egress allowlist matters.

    `repo` is "owner/name"; the token is narrowed to it because the agent can read this env.
    A run with no repository gets no GitHub token: an un-narrowed one would be the whole installation.
    """
    env = {k: os.environ[k] for k in _SANDBOX_ENV_KEYS if k in os.environ}
    if repo:
        env["GITHUB_TOKEN"] = _repo_scoped_github_token(repo)
    return env


def _require_narrow_sandbox_token(token: str) -> str:
    """A classic PAT cannot be narrowed to the run's repo, and the agent can read the sandbox env."""
    if not token.startswith("ghp_"):
        return token
    if os.environ.get("FACTORY_ALLOW_CLASSIC_PAT_IN_SANDBOX") == "1":
        logger.warning("FACTORY_ALLOW_CLASSIC_PAT_IN_SANDBOX=1: handing a classic PAT to the sandbox; the agent can read it")
        return token
    raise NonRetryableCycleError(
        "the worker's GitHub token is a classic PAT (ghp_...), which reaches every repo its owner can and "
        "cannot be narrowed for the sandbox. Use a fine-grained PAT limited to the factory's repositories, "
        "or a GitHub App (set FACTORY_ALLOW_CLASSIC_PAT_IN_SANDBOX=1 to accept the risk)"
    )


def _repo_scoped_github_token(repo: str) -> str:
    return _require_narrow_sandbox_token(get_installation_token(
        repositories=[repo.split("/")[-1]], permissions=SANDBOX_TOKEN_PERMISSIONS,
    ))


def rewrite_for_docker_networking(env_vars: dict[str, str]) -> None:
    """Rewrite Langfuse localhost URLs so services inside Docker reach the host."""
    if "LANGFUSE_HOST" not in env_vars and "LANGFUSE_BASE_URL" not in env_vars:
        env_vars["LANGFUSE_BASE_URL"] = "http://host.docker.internal:3002"
        return
    for key in ("LANGFUSE_HOST", "LANGFUSE_BASE_URL"):
        if key in env_vars:
            env_vars[key] = (
                env_vars[key]
                .replace("localhost", "host.docker.internal")
                .replace("127.0.0.1", "host.docker.internal")
            )


def provision_scratch_workspace(run_id: str, state: FactoryState) -> FactoryState:
    """Allocate an isolated empty workspace directory for no-RepoUrl runs.

    Nested one level under run_dir so destroy_sandbox's dirname(workspace)
    lands on run_dir rather than /tmp.
    """
    run_dir = tempfile.mkdtemp(prefix=f"factory-run-{run_id}-")
    safe_ws = os.path.join(run_dir, "ws")
    os.makedirs(safe_ws, exist_ok=True)
    return state.model_copy(update={"workspace": safe_ws})


def rewind_workspace_if_requested(reset_to_sha: str | None, workspace: str | None, *,
                                  container_id: str | None = None) -> None:
    """Reset the branch to a prior commit when rewinding a run, inside the sandbox when there is one."""
    if not reset_to_sha or not workspace:
        return
    git = _git_in(workspace, container_id)
    _require(git("reset", "--hard", reset_to_sha), f"cannot rewind to {reset_to_sha}")
