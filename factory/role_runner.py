"""Schema-validated role runner.

Loads a role config from factory/roles/<role>.yaml, runs the PI recipe, and
validates the output against a Pydantic schema. Retries once with the validation
error injected into the prompt so the model can correct.

When the role config specifies a pi_extension and output_file, the runner reads
structured output from the file the extension writes (tool-use-forced path)
rather than parsing the assistant's text (text-parsing fallback path).

    result = run_role_with_schema(
        "reviewer",
        {"workspace": ws},
        ReviewerOutput,
        fake_model_url=server.base_url,   # test path
    )
    # or in the real pipeline:
    result = run_role_with_schema(
        "reviewer",
        {"workspace": ws},
        ReviewerOutput,
        env=pre_built_env,
        container_id=state.get("container_id"),
    )
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Type

import yaml

from factory.agent_backend import dispatch_role_agent
from factory.isolation import isolation_for_role
from factory.agents.backends.pi import (
    run_pi, tokens_per_turn, PIProcessExitedEarly, PIResult,
)
from factory.role_usage import record_role_usage

# Re-exported: callers and tests reach these through factory.role_runner.
from factory.role_failures import AgentExecutionError, RoleOutputInvalid  # noqa: F401
from factory.role_output_handoff import (  # noqa: F401
    T, _cleanup_output, _output_file_path, _prepare_output_dir, _read_output,
    _recovered_verdict_after_kill,
)
from factory.role_workspace_locks import _enforce_readonly
from factory.role_pi_flags import _env_for_fake_model, _pi_flags_and_env
from factory.role_provider_retry import (
    _classify_attempt, _provider_failure_error, _wait_out_provider,
)
from factory.role_text_reply import (  # noqa: F401
    _extract_json, _params_for_attempt, _parse_and_validate, _retry_message,
)

_ROLES_DIR = Path(__file__).parent / "roles"
_logger = logging.getLogger(__name__)


def run_role_with_schema(
    role_name: str,
    params: dict,
    schema: Type[T],
    *,
    workspace: str | None = None,
    env: dict | None = None,
    fake_model_url: str | None = None,
    container_id: str | None = None,
    artifacts_sink=None,
    toolchain=None,
) -> T:
    """Run a PI role, parse its text output, and validate against schema.

    On validation failure, retries up to max_retries times with the error
    message appended to the task prompt via the recipe's retry_message param.
    Raises RoleOutputInvalid when all retries are exhausted.
    """
    role_cfg = _load_role_config(role_name)
    recipe = role_cfg["recipe"]
    max_retries = int(role_cfg.get("max_retries", 1))
    resolved_env = env if env is not None else _env_for_fake_model(fake_model_url)
    resolved_ws = workspace or params.get("workspace", "")
    isolation = isolation_for_role(role_cfg, resolved_env)

    extra_flags, output_env = _pi_flags_and_env(role_cfg, resolved_ws, container_id)
    merged_env = {**resolved_env, **output_env}
    output_path = _output_file_path(role_cfg, resolved_ws, container_id)

    _enforce_readonly(role_cfg, container_id, role_name)

    total_attempts = max_retries + 1

    def call_pi(attempt: int, last_error: str):
        run_params = _params_for_attempt(params, attempt, last_error, role_cfg)
        return dispatch_role_agent(
            recipe, run_params, container_id=container_id, workspace=resolved_ws,
            env=merged_env, artifacts_sink=artifacts_sink, extra_pi_flags=extra_flags or None,
            isolation=isolation, output_file=str(output_path) if output_path else None,
            log_label=f"{role_name} attempt {attempt + 1}/{total_attempts}",
            terminal_tool_name=role_cfg.get("submit_tool"), schema=schema,
            role_readonly="." in (role_cfg.get("readonly") or []), pi_runner=run_pi,
            tools=role_cfg.get("pi_tools"), toolchain=toolchain,
        )

    return _run_role_engine(
        role_name, schema, output_path, isolation, max_retries, call_pi, container_id,
    )


def _run_role_engine(
    role_name: str,
    schema: Type[T],
    output_path: Path | None,
    isolation,
    max_retries: int,
    call_pi: Callable[[int, str], PIResult],
    container_id: str | None = None,
) -> T:
    """Shared attempt loop with independent content-retry and provider-outage budgets."""
    total_attempts = max_retries + 1
    total_tokens = 0
    total_turns = 0
    last_error = ""
    last_category: str | None = None
    content_attempt = 0
    provider_failures = 0
    while True:
        _cleanup_output(output_path, container_id)
        _prepare_output_dir(output_path, isolation, container_id)
        try:
            result = call_pi(content_attempt, last_error)
        except PIProcessExitedEarly as exc:
            parsed = _recovered_verdict_after_kill(output_path, schema, container_id)
            if parsed is None:
                raise
            _logger.warning(
                "role_runner: %s attempt %d/%d — pi process exited early (%s) "
                "but its verdict was already written to disk; using it instead "
                "of failing the run", role_name, content_attempt + 1, total_attempts, exc,
            )
            _cleanup_output(output_path, container_id)
            return parsed
        total_tokens += result.tokens
        total_turns += result.turns
        record_role_usage(result.tokens, result.turns)
        if output_path is not None:
            parsed, last_category, last_error = _read_output(
                output_path, schema, result.tool_validation_errors,
                result.provider_errors, result.text, container_id,
            )
        else:
            parsed, last_error = _parse_and_validate(result.text, schema)
            last_category = None

        action = _classify_attempt(parsed, result)
        if action == "accept":
            _log_role_token_summary(role_name, content_attempt + 1, total_tokens, total_turns)
            _cleanup_output(output_path, container_id)
            return parsed
        if action == "provider_retry":
            provider_failures += 1
            if error := _provider_failure_error(role_name, provider_failures, result):
                _log_role_token_summary(role_name, content_attempt + 1, total_tokens, total_turns)
                raise error
            _wait_out_provider(provider_failures, role_name, result)
            continue
        content_attempt += 1
        _logger.warning("role_runner: %s attempt %d/%d gave no usable report: %s",
                        role_name, content_attempt, total_attempts, last_error[:1000])
        if content_attempt > max_retries:
            _log_role_token_summary(role_name, total_attempts, total_tokens, total_turns)
            raise RoleOutputInvalid(role_name, total_attempts, last_error, category=last_category)


def _log_role_token_summary(
    role_name: str, sub_attempts: int, total_tokens: int, total_turns: int,
) -> None:
    """Report the unit a human actually compares across runs.

    Per-sub-attempt "PI subprocess" lines undercount or overcount a node's real
    cost — a node can take up to max_retries+1 PI calls. This is the sum, plus
    tokens/turn so a token spike is diagnosable as repetition (many turns) vs.
    context accumulation (few turns) without a follow-up investigation (fix #33).
    """
    _logger.info(
        "role_runner: %s finished (sub_attempts=%d, total_tokens=%d, total_turns=%d, "
        "tokens_per_turn=%.1f)",
        role_name, sub_attempts, total_tokens, total_turns,
        tokens_per_turn(total_tokens, total_turns),
    )


def _load_role_config(role_name: str) -> dict:
    path = _ROLES_DIR / f"{role_name}.yaml"
    with open(path) as f:
        return yaml.safe_load(f) or {}
