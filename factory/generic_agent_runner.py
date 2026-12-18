"""Registry-backed generic agent execution without Temporal coupling."""

from __future__ import annotations

import asyncio
import logging

import factory.agents.backends.pi as _pi
import factory.role_runner as _role_runner
from factory.agent_report import as_agent_sees_it, reported
from factory.agent_backend import dispatch_direct_agent
from factory.agents.tool_policy import UnknownToolError
from factory.generic_agent_setup import (  # noqa: F401  (re-exported: the pin contract tests import these here)
    GenericAgentSetup, generic_max_retries, generic_role_cfg, prepare_generic_agent,
    resolve_generic_env as _resolve_generic_env, schema_from_output_contract,
)
from factory.engine_launch import capture_engine_launch, engine_launch_evidence
from factory.generic_executor import render_task_prompt
from factory.locked_paths import LockedPathsError, locked_paths_kept, with_undo_note
from factory.role_usage import capture_role_usage, usage_evidence
from factory.run_registry import RunRegistry, default_registry

logger = logging.getLogger(__name__)

# The loop decides what follows a failed agent, usually publishing the work done so far. Raising
# past it ends the run on the spot and throws that work away.
_AGENT_FAILURES = (
    LockedPathsError,
    # A tool name the engine cannot express: the node fails and the loop routes it, not a traceback.
    UnknownToolError,
    _role_runner.RoleOutputInvalid, _role_runner.AgentExecutionError,
    _pi.TurnBudgetExceeded, _pi.PIProcessExitedEarly, _pi.PIProducedNoTokens, _pi.PIExtensionNotLoaded,
)
_REGISTRY: RunRegistry | None = None


def _run_registry() -> RunRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = default_registry()
    return _REGISTRY


async def await_blocking_with_registration(
    fn,
    *,
    run_id: str | None = None,
    interval_seconds: float = 30.0,
):
    """Run blocking callable in a worker thread while renewing RunRegistry and killing PI on cancel."""
    task = asyncio.ensure_future(asyncio.to_thread(fn))
    try:
        while not task.done():
            if run_id:
                _run_registry().register(run_id)
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=interval_seconds)
            except asyncio.TimeoutError:
                pass
    except asyncio.CancelledError:
        _pi.kill_active_process()
        raise
    return await task


async def run_generic_agent(
    state: dict,
    config: dict,
    *,
    run_id: str | None = None,
) -> dict:
    """Run an agent/evaluator node through role_runner's hardened engine."""
    role = config.get("node_name") or "node"
    node_env, resolved_binding = _resolve_generic_env(state, config, role)
    prompt = render_task_prompt(config.get("task_prompt_template", ""), as_agent_sees_it(state))
    with capture_role_usage() as usage, capture_engine_launch() as launch:
        try:
            patch = await _run_prepared_agent(state, config, role, prompt, node_env, run_id)
        except _AGENT_FAILURES as exc:
            patch = {"error": str(exc)}
    ev = {**(usage_evidence(usage) or {}), **(engine_launch_evidence(launch) or {})}
    return {"resolved_model_binding": resolved_binding, **patch, **({"step_evidence": ev} if ev else {})}


async def _run_prepared_agent(state, config, role, prompt, node_env, run_id) -> dict:
    setup = prepare_generic_agent(state, config, node_env)
    container_id = state.get("container_id")
    _role_runner._enforce_readonly(setup.role_cfg, container_id, role)
    last_attempt_text = [""]

    def run_engine():
        with locked_paths_kept(setup.role_cfg, container_id, state.get("workspace") or None) as undone:
            parsed = _role_runner._run_role_engine(
                role, setup.schema, setup.output_path, setup.isolation, setup.max_retries,
                _attempt_runner(state, role, prompt, setup, last_attempt_text), container_id)
        return parsed, undone

    parsed, undone = await await_blocking_with_registration(run_engine, run_id=run_id)
    return {"agent_output": last_attempt_text[0],
            **with_undo_note(reported(role, parsed.model_dump()), undone)}


def _attempt_runner(state: dict, role: str, prompt: str, setup: GenericAgentSetup, last_attempt_text: list):
    total_attempts = setup.max_retries + 1
    submit_tool = setup.submit_tool

    def call_pi(attempt: int, last_error: str):
        retry = _role_runner._retry_message(last_error, tool_name=submit_tool)
        result = dispatch_direct_agent(
            system_prompt=setup.system_prompt, task_prompt=prompt if attempt == 0 else f"{prompt}\n\n{retry}",
            workspace=state.get("workspace", ""), container_id=state.get("container_id"), env=setup.node_env,
            extra_pi_flags=setup.extra_flags or None,
            output_file=str(setup.output_path) if setup.output_path else None, isolation=setup.isolation,
            log_label=f"{role} attempt {attempt + 1}/{total_attempts}", terminal_tool_name=submit_tool,
            submit_schema=setup.submit_schema, role_readonly="." in setup.role_cfg["readonly"],
            pi_direct_runner=_pi.run_pi_direct, tools=setup.tools,
            toolchain=setup.toolchain, submit_contract=setup.mcp_submit,
        )
        last_attempt_text[0] = result.text
        return result

    return call_pi
