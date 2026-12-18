"""Cycle initialization, sandbox provisioning, and teardown."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os

from factory.agent_workspace import create_sandbox, destroy_sandbox, engine_support, resolve_toolchains
from factory.agent_workspace.docker import _sandbox_image
from factory.cycle_input import LoopCycleInput
from factory.repository_requirement import require_repository
from factory.engines.support_check import engine_binaries, require_run_supported, run_engine
from factory.result import Err, Ok
from factory.cycle_observability import attach_run_trace, flush_observability
from factory.cycle_pause import published_commit
from factory.cycle_provider_env import (
    NonRetryableCycleError, PROVIDER_INDICATOR_KEYS, discover_provider_env,
    reject_missing_provider_env, resolve_egress_allowlist, resolve_provider_env,  # noqa: F401
)
from factory.pipeline.step_policy import _apply_patch
from factory.sandbox_creation import create_sandbox_or_reap
from factory.sandbox_mode_selection import (
    _resolve_sandbox_mode, remember_and_set_sandbox_mode, restore_sandbox_mode, sandbox_egress_allowlist,
)
from factory.run_registry import RunRegistry, default_registry
from factory.runtime_artifacts import (
    collect_closure_mcp_servers, inject_mcp_env, is_observer_mode, is_repo_absent_or_none, maybe_login_ghcr,
)
from factory.secrets.preflight import require_secrets_held_by_this_worker
from factory.secrets.sandbox_env import sandbox_secret_env
from factory.state import FactoryState, RunStatus
from factory.state_factory import build_initial_state
from factory.state_restore import restorable_state_fields
from factory.workspace_prep import (
    SAVED_WORK, SAVED_WORK_NOTE, collect_sandbox_env, prepare_branch,
    provision_scratch_workspace, restore_saved_work, rewrite_for_docker_networking, rewind_workspace_if_requested,
)

logger = logging.getLogger(__name__)
_REGISTRY: RunRegistry | None = None

__all__ = [
    "NonRetryableCycleError",
    "PROVIDER_INDICATOR_KEYS",
    "cleanup_cycle_sandbox",
    "initialize_cycle_state",
    "reject_missing_provider_env",
    "resolve_egress_allowlist",
    "resolve_provider_env",
]


def _run_registry() -> RunRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = default_registry()
    return _REGISTRY


def _build_state_from_input(inp: LoopCycleInput, provider_env: dict[str, str]) -> FactoryState:
    args = argparse.Namespace(
        task=inp.Description,
        repo=inp.Repo,
        task_id=inp.TaskId,
        run_id=inp.RunId,
        blueprint=inp.LoopName,
        context_file=inp.ContextFilePath,
        repo_url=inp.RepoUrl,
        workspace=None,
        github_issue_number=inp.GithubIssueNumber,
        source_branch=inp.SourceBranch,
        jira_issue_key=inp.JiraIssueKey,
    )
    state = build_initial_state(args)
    return state.model_copy(update={"provider_env": provider_env, "status": RunStatus.RUNNING, "project_id": inp.ProjectId})


async def _provision_sandbox(
    inp: LoopCycleInput, state: FactoryState, provider_env: dict[str, str], *, observer: bool = False,
) -> FactoryState:
    sandbox_mode = _resolve_sandbox_mode(inp)
    active_mode = (sandbox_mode or os.environ.get("FACTORY_SANDBOX_MODE", "")).strip().lower()
    sandbox_image = None if ((sandbox_mode in ("local", "codespaces") or active_mode == "codespaces") and not inp.Stack) else _sandbox_image(inp.Stack)
    if sandbox_image and sandbox_image.startswith("ghcr.io/"):
        await maybe_login_ghcr(sandbox_image, os.environ.get("ORCHESTRATOR_URL") or os.environ.get("FACTORY_API_URL"))
    # Before any env mutation or sandbox: an unsupported engine/sandbox pairing leaves nothing to clean up.
    toolchains = await _require_engines_declared(inp, active_mode, sandbox_image)
    state = state.model_copy(update={"engine_toolchains": toolchains, "run_engine": run_engine(inp.Closure)})
    if sandbox_mode:
        remember_and_set_sandbox_mode(inp.RunId, sandbox_mode)
    env_vars = collect_sandbox_env(inp.Repo)
    if active_mode != "codespaces":
        rewrite_for_docker_networking(env_vars)
    env_vars = inject_mcp_env(env_vars, collect_closure_mcp_servers(inp.Closure))
    if sandbox_mode:
        env_vars["FACTORY_SANDBOX_MODE"] = sandbox_mode
    sandbox_env = {**env_vars, **sandbox_secret_env(provider_env, inp.Closure)}
    _run_registry().register(inp.RunId)
    container_id, workspace = await create_sandbox_or_reap(
        create_sandbox, cleanup_cycle_sandbox, inp, sandbox_env, sandbox_image, state["branch"], sandbox_egress_allowlist(active_mode, provider_env, inp.Closure),
    )
    state = state.model_copy(update={"container_id": container_id, "workspace": workspace})
    try:
        state = await _with_resolved_toolchains(state, container_id, active_mode)
        return await _prepare_workspace(inp, state, observer=observer, active_mode=active_mode)
    except BaseException:
        await cleanup_cycle_sandbox(container_id, workspace, inp.RunId)
        raise


async def _with_resolved_toolchains(state: FactoryState, container_id: str | None, active_mode: str) -> FactoryState:
    # Declared before the sandbox existed; a backend whose home is only knowable now corrects it here.
    resolved = await asyncio.to_thread(resolve_toolchains, container_id, state.engine_toolchains, active_mode or None)
    return state.model_copy(update={"engine_toolchains": resolved})


async def _require_engines_declared(inp: LoopCycleInput, active_mode: str, image: str | None) -> dict:
    """Ask the sandbox driver what it declares and refuse the run if its pinned engines are not there."""
    declared = await asyncio.to_thread(
        engine_support, image, engine_binaries(inp.Closure), mode=active_mode or None,
    )
    match declared:
        case Ok(support):
            require_run_supported(inp.Closure, support)
            return dict(support.toolchains)
        case Err(error):
            raise NonRetryableCycleError(error)


async def _prepare_workspace(inp: LoopCycleInput, state: FactoryState, *, observer: bool, active_mode: str) -> FactoryState:
    # Every sandbox mode, Codespaces included, runs git through exec_in_sandbox, so each starts its branch the same way.
    if not observer:
        return await asyncio.to_thread(_start_branch, inp, state)
    if _continues_saved_work(inp):
        raise NonRetryableCycleError("an observer run cannot continue saved work: its workspace is read-only")
    return state


def _continues_saved_work(inp: LoopCycleInput) -> bool:
    return inp.BoundParams.get("start_from") == SAVED_WORK


def _start_branch(inp: LoopCycleInput, state: FactoryState) -> FactoryState:
    # A rewind names its own commit and resets to it later.
    continue_from = None if inp.ResetToSha else published_commit(inp.StateJson)
    if inp.ResetToSha or continue_from or not _continues_saved_work(inp):
        prepare_branch(state["workspace"], state["branch"], continue_from, container_id=state.get("container_id"))
        return state
    restore_saved_work(state["workspace"], state["branch"], container_id=state.get("container_id"))
    return state.model_copy(update={"feedback_reason": SAVED_WORK_NOTE})


async def initialize_cycle_state(inp: LoopCycleInput) -> FactoryState:
    """Provision sandbox/workspace and build initial FactoryState for a claimed cycle."""
    require_secrets_held_by_this_worker(inp.Closure)
    raw_provider_env = discover_provider_env(inp)
    provider_env = resolve_provider_env(
        raw_provider_env, inp.Model, inp.RedisUrl, inp.ContextServiceUrl,
    )
    execution_mode = getattr(inp, "ExecutionMode", None) or getattr(inp, "execution_mode", None)
    observer = is_observer_mode(execution_mode, inp.Closure)
    if observer:
        provider_env = {**provider_env, "FACTORY_EXECUTION_MODE": "observer", "FACTORY_WORKSPACE_READONLY": "1"}
    state = _build_state_from_input(inp, provider_env)
    if not is_repo_absent_or_none(inp.RepoUrl):
        state = await _provision_sandbox(inp, state, provider_env, observer=observer)
    else:
        if not observer:
            require_repository(inp.Closure)
        state = provision_scratch_workspace(inp.RunId, state)
    if not observer:
        rewind_workspace_if_requested(inp.ResetToSha, state.get("workspace"), container_id=state.get("container_id"))
    state = attach_run_trace(
        run_id=inp.RunId, task_id=inp.TaskId, description=inp.Description,
        repo=inp.Repo, loop_name=inp.LoopName, github_issue=inp.GithubIssueNumber, state=state,
    )
    if inp.StateJson:
        state = _apply_patch(state, restorable_state_fields(inp.StateJson))
    return _apply_patch(state, inp.Carry) if inp.Carry else state


async def cleanup_cycle_sandbox(
    container_id: str | None,
    workspace: str | None,
    run_id: str | None = None,
) -> None:
    """Tear down sandbox container/workspace and unregister from active runs."""
    try:
        if container_id or workspace:
            await asyncio.to_thread(destroy_sandbox, container_id, workspace)
    finally:
        if run_id:
            _run_registry().unregister(run_id)
            restore_sandbox_mode(run_id)
    flush_observability()
