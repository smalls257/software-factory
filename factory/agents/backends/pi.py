"""PI coding-agent backend — RPC subprocess mode.

PI is launched as `pi --mode rpc --no-session`. We send JSONL commands over
stdin and parse JSONL events from stdout.

Provider selection: a custom base URL means the local/self-hosted entry in models.json; otherwise
PI_PROVIDER / PI_MODEL (stamped from the pinned provider) decide. An ambient API key never picks a
provider: that was a guess about the worker's environment, not a fact from the pin.
"""

from __future__ import annotations

import os
import time
from typing import TYPE_CHECKING, Callable

import yaml
from factory.agents.prompt_templates import render_prompt_template

from factory.engines.types import EngineToolchain, OutputContract

# Names in this block that pi.py itself does not call are re-exported: callers and tests import them from here.
from factory.agents.backends._pi_budget import (  # noqa: F401
    _budget_outcome,
    _record_early_exit,
    _turn_budget_watchdog,
)
from factory.agents.backends._pi_command import (  # noqa: F401
    _FORWARDED_KEYS,
    _build_invocation,
    _build_rpc_commands,
    _container_cmd,
    _detect_provider,
    _local_cmd,
    _model_command,
)
from factory.agents.backends._pi_config import (  # noqa: F401
    CONTAINER_WORKSPACE,
    _cleanup_pi_config,
    _detect_base_url,
    _detect_mcp_servers,
    _mcp_json,
    _models_json,
    _remove_sandbox_files,
    _resolve_budget_int,
    _resolve_context_window,
)
from factory.agents.backends._pi_events import (  # noqa: F401
    _accumulate_state,
    _parse_stdout_event,
    _trace_event,
)
from factory.agents.backends._pi_identity import (  # noqa: F401
    ModelIdentityAnswerTimeout,
    ModelIdentityMismatch,
    ModelIdentityUnreachable,
    _identities_match,
    assert_model_identity,
)
from factory.agents.backends._pi_io import (  # noqa: F401
    _abort_after_terminal_submit,
    _iter_lines,
    _pipe_stdout,
)
from factory.agents.backends._pi_outcomes import (  # noqa: F401
    BudgetOutcome,
    PIExtensionNotLoaded,
    PIProcessExitedEarly,
    PIProducedNoTokens,
    PIResult,
    ProcessExitOutcome,
    TurnBudget,
    TurnBudgetExceeded,
    ZeroTokenOutcome,
)
from factory.agents.backends._pi_process import (  # noqa: F401
    _current_output_callback,
    _direct_kill,
    _kill_proc_tree,
    _record_active_process,
    _sudo_kill,
    install_active_process_handle,
    kill_active_process,
    set_output_callback,
)
from factory.agents.backends._pi_run import (  # noqa: F401
    PI_TIMEOUT_SECONDS,
    _build_pi_result,
    _run_subprocess,
    _start_pi_tasks,
    tokens_per_turn,
)
from factory.agents.backends._pi_stdin import (  # noqa: F401
    _send_stdin,
    _stdin_watchdog,
)
from factory.agents.backends._pi_survivors import (  # noqa: F401
    _log_surviving_children,
    format_process_for_log,
)
from factory.agents.backends._pi_workspace import (  # noqa: F401
    PiConfigFiles,
    _agent_home,
    _exclude_pi_dir_from_git,
    _require_extensions_present,
    _write_pi_config,
    with_submit_hint,
)
from factory.agents.backends._pi_logging import logger


if TYPE_CHECKING:
    from factory.agent_backend import AgentResult


# ── Constants ─────────────────────────────────────────────────────────────────

# Recipes live at factory/recipes/ — pi.py sits two dirs deeper under
# factory/agents/backends/, so step up twice to reach the package root.
_HOST_RECIPES_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "recipes")
)


# Bounds the agent LOOP itself, not just the subprocess wall: a test_writer ground for 32 minutes at
# ~1 tool call/75s with nothing noticing until PI_TIMEOUT_SECONDS. A healthy coder run took ~2.7 min.
# 1500s lets all 50 turns run at a steady ~21s each (a slow-turn stall is caught first); 50 turns
# catches the other stall shape, a fast cheap loop that burns turns without burning wall-clock.
PI_MAX_TURNS_DEFAULT = int(os.environ.get("PI_MAX_TURNS", "50"))


PI_TURN_BUDGET_SECONDS_DEFAULT = int(os.environ.get("PI_TURN_BUDGET_SECONDS", "1500"))


# ── Recipe rendering ──────────────────────────────────────────────────────────

def _render_recipe(recipe_name: str, params: dict) -> tuple[str, str]:
    """Render Jinja2 recipe YAML → (system_prompt, task_prompt)."""
    recipe_path = os.path.join(_HOST_RECIPES_DIR, recipe_name)
    with open(recipe_path) as f:
        raw = yaml.safe_load(f) or {}
    system = render_prompt_template(raw.get("instructions", ""), params)
    task = render_prompt_template(raw.get("prompt", ""), params)
    return system, task


# ── Parameter + invocation helpers ───────────────────────────────────────────

def _resolve_params(params: dict, workspace: str, container_id: str | None) -> tuple[dict, str]:
    """Remap workspace path to container path when running in sandbox mode."""
    if not container_id:
        return params, workspace
    resolved = {k: CONTAINER_WORKSPACE if v == workspace else v for k, v in params.items()}
    return resolved, CONTAINER_WORKSPACE


# ── Public entry point ────────────────────────────────────────────────────────

def _finalize_artifacts(sink, result: PIResult) -> None:
    """Write final outcome to the artifacts sink after a PI run."""
    sink.finalize(
        succeeded=result.succeeded,
        status=result.status,
        tokens=result.tokens,
        returncode=result.returncode,
        text=result.text,
    )


def _execute_pi(
    *,
    system_prompt: str,
    task_prompt: str,
    workspace: str,
    container_id: str | None,
    env: dict,
    artifacts_sink=None,
    extra_pi_flags: list[str] | None = None,
    isolation=None,
    output_file: str | None = None,
    log_label: str,
    terminal_tool_name: str | None = None,
    toolchain: EngineToolchain | None = None,
    submit_contract: OutputContract | None = None,
) -> PIResult:
    """Shared subprocess execution path — called by both run_pi and run_pi_direct.

    log_label names the caller (role + sub-attempt, e.g. "coder attempt 1/2") so
    the log line below is self-attributing — a run makes up to N sub-attempts
    per role and prior lines gave no way to tie a duration/token count to either.
    """
    t0 = time.monotonic()
    cb = _current_output_callback()

    assert_model_identity(env, log_label=log_label)
    config_files = _write_pi_config(container_id, workspace, env, toolchain, submit_contract)
    _require_extensions_present(container_id, extra_pi_flags or [])
    cmd, cwd, run_env = build_pi_invocation(
        system_prompt=with_submit_hint(system_prompt, submit_contract), workspace=workspace,
        container_id=container_id, env=env, extra_pi_flags=extra_pi_flags,
        isolation=isolation,
    )
    commands = _build_rpc_commands(task_prompt, env)
    combined_cb = _make_combined_callback(cb, artifacts_sink)

    # Per-role budget rides on env — the same seam context-service profiles,
    # catalog config, and .env defaults already use (build_role_env in
    # factory/nodes/_shared.py). No hardcoded per-role table: nothing today
    # justifies deviating from the global default (see constants above).
    budget = TurnBudget(
        max_turns=_resolve_budget_int(env, "PI_MAX_TURNS", PI_MAX_TURNS_DEFAULT),
        wall_seconds=_resolve_budget_int(env, "PI_TURN_BUDGET_SECONDS", PI_TURN_BUDGET_SECONDS_DEFAULT),
    )

    try:
        result = _run_subprocess(
            cmd, commands, cwd=cwd, env=run_env, callback=combined_cb,
            budget=budget, log_label=log_label, isolation=isolation, output_file=output_file,
            terminal_tool_name=terminal_tool_name,
        )
    finally:
        _cleanup_pi_config(config_files.host_paths)
        if container_id:
            _remove_sandbox_files(container_id, config_files.sandbox_paths)

    if artifacts_sink is not None:
        _finalize_artifacts(artifacts_sink, result)

    elapsed = time.monotonic() - t0
    # result.status can read "completed" for a process PI already reported
    # agent_end for and was then killed — succeeded is the honest outcome,
    # status/exit are kept alongside it for diagnosis, not as the headline.
    outcome = "success" if result.succeeded else "failed"
    logger.info(
        "PI subprocess[%s]: %.1fs (outcome=%s, status=%s, tokens=%d, turns=%d, "
        "tokens_per_turn=%.1f, exit=%d)",
        log_label, elapsed, outcome, result.status, result.tokens, result.turns,
        tokens_per_turn(result.tokens, result.turns), result.returncode,
    )
    if result.provider_errors:
        # Logged separately at WARNING: a run that never reached the model is a
        # configuration or connectivity fault, not an agent-quality outcome, and
        # must not be read past as one more failed attempt.
        logger.warning(
            "PI subprocess[%s]: provider call never succeeded — %s",
            log_label, "; ".join(result.provider_errors),
        )
    if result.post_submit_tool_calls:
        # Sensor: abort() lost the race against an already in-flight LLM
        # turn. Named and counted (not silently folded into "turns") so #33's
        # thrashing analysis can exclude this run's post-submit activity
        # instead of mistaking it for genuine repetition.
        logger.warning(
            "PI subprocess[%s]: %d tool call(s) observed after abort was sent "
            "for the terminal submit — result on disk is authoritative, this "
            "work is unreviewed waste", log_label, result.post_submit_tool_calls,
        )
    if result.extension_failure is not None:
        raise PIExtensionNotLoaded(log_label=log_label, stderr_line=result.extension_failure)
    if result.budget_outcome is not None:
        raise TurnBudgetExceeded(log_label=log_label, outcome=result.budget_outcome)
    if result.process_exit_outcome is not None:
        raise PIProcessExitedEarly(log_label=log_label, outcome=result.process_exit_outcome)
    if result.zero_token_outcome is not None:
        raise PIProducedNoTokens(log_label=log_label, outcome=result.zero_token_outcome)
    return result


def build_pi_invocation(
    *,
    system_prompt: str,
    workspace: str,
    container_id: str | None,
    env: dict[str, str],
    extra_pi_flags: list[str] | None = None,
    isolation=None,  # IsolationStrategy | None — resolved strategy from the caller;
    # None here means "no strategy was resolved by the caller", which _local_cmd
    # then falls back to get_isolation() for. It must NOT be hardcoded to None
    # once a caller (role_runner via run_pi/_execute_pi) has already resolved one.
) -> tuple[list[str], str | None, dict | None]:
    """Build PI subprocess command, cwd, and run_env without loading any YAML."""
    cmd, cwd, run_env = _build_invocation(
        container_id, workspace, env, isolation, system=system_prompt,
    )
    if extra_pi_flags:
        cmd = cmd + extra_pi_flags
    return cmd, cwd, run_env


def run_pi_direct(
    *,
    system_prompt: str,
    task_prompt: str,
    workspace: str,
    container_id: str | None = None,
    env: dict[str, str] | None = None,
    extra_pi_flags: list[str] | None = None,
    output_file: str | None = None,
    artifacts_sink=None,
    isolation=None,
    log_label: str = "direct",
    terminal_tool_name: str | None = None,
    toolchain: EngineToolchain | None = None,
    submit_contract: OutputContract | None = None,
) -> PIResult:
    """Run PI with explicit prompts — no YAML recipe loading."""
    return _execute_pi(
        system_prompt=system_prompt,
        task_prompt=task_prompt,
        workspace=workspace,
        container_id=container_id,
        env=env or {},
        artifacts_sink=artifacts_sink,
        extra_pi_flags=extra_pi_flags,
        isolation=isolation,
        output_file=output_file,
        log_label=log_label,
        terminal_tool_name=terminal_tool_name,
        toolchain=toolchain,
        submit_contract=submit_contract,
    )


def _write_run_provenance(
    sink, recipe_name: str, env: dict, params: dict, system: str, task: str,
) -> None:
    """Write pre-run provenance so a crash still leaves inputs on disk."""
    sink.write_meta(
        recipe=recipe_name,
        model_provider=env.get("PI_PROVIDER") or _detect_provider(env),
        model_id=env.get("PI_MODEL"),
        base_url=_detect_base_url(env),
        params=params,
    )
    sink.write_rendered(system, task, mcp_servers=_detect_mcp_servers(env))


def run_pi(
    recipe_name: str,
    params: dict,
    *,
    container_id: str | None,
    workspace: str,
    env: dict,
    artifacts_sink=None,  # ArtifactsSink | None — avoided import to keep this file stable
    extra_pi_flags: list[str] | None = None,
    isolation=None,  # IsolationStrategy | None — per-role override for _local_cmd
    output_file: str | None = None,
    log_label: str | None = None,
    terminal_tool_name: str | None = None,
    toolchain: EngineToolchain | None = None,
    submit_contract: OutputContract | None = None,
) -> PIResult:
    """Run a PI recipe in RPC mode, locally or inside a sandbox.

    log_label defaults to recipe_name when the caller doesn't supply one — a
    role/attempt-aware label (from role_runner) is preferred where available.
    terminal_tool_name, when given, names the role's submit tool (role
    config's submit_tool — see factory/roles/*.yaml) so a completed submit
    can trigger a real RPC abort instead of waiting out ctx.shutdown()'s
    dead flag (tracker #109).
    """
    resolved_params, resolved_workspace = _resolve_params(params, workspace, container_id)
    system, task = _render_recipe(recipe_name, {**resolved_params, "workspace": resolved_workspace})

    if artifacts_sink is not None:
        _write_run_provenance(artifacts_sink, recipe_name, env, resolved_params, system, task)

    return _execute_pi(
        system_prompt=system,
        task_prompt=task,
        workspace=workspace,
        container_id=container_id,
        env=env,
        artifacts_sink=artifacts_sink,
        extra_pi_flags=extra_pi_flags,
        isolation=isolation,
        output_file=output_file,
        log_label=log_label or recipe_name,
        terminal_tool_name=terminal_tool_name,
        toolchain=toolchain,
        submit_contract=submit_contract,
    )


def _make_combined_callback(primary, sink) -> Callable[[dict], None] | None:
    """Return a callback that forwards events to both primary callback and sink."""
    if sink is None:
        return primary
    if primary is None:
        return sink.append_event

    def _combined(event: dict) -> None:
        try:
            primary(event)
        # Boundary: primary callback is user-supplied. Log the type so a buggy
        # callback is visible, but always run the sink so artifacts are recorded.
        except Exception as exc:
            logger.exception("expected boundary failure: %s", type(exc).__name__)
        sink.append_event(event)

    return _combined


# ── Backend implementation ────────────────────────────────────────────────────

class PIBackend:
    """Agent backend that runs PI coding agent in RPC subprocess mode."""

    def run(
        self,
        recipe: str,
        params: dict,
        container_id: str | None,
        workspace: str,
        env: dict,
        extra_flags: list[str] | None = None,
    ) -> "AgentResult":
        from factory.agent_backend import AgentResult
        result = run_pi(recipe, params, container_id=container_id, workspace=workspace, env=env)
        return AgentResult(
            text=result.text,
            succeeded=result.succeeded,
            tokens=result.tokens,
            status=result.status,
            raw_output=result.raw_stderr,
            turns=result.turns,
        )
