"""Shared helpers used across all node implementations.

Prevents a God Module: timing, tracing, model-binding records, git publishing and
gate patches live in their own modules and are re-exported here for existing callers.
What stays is sandbox execution and the run-scoped model/provider env resolution.
"""

from __future__ import annotations

import logging
import os
import subprocess

from factory.isolation.bounded_run import run_bounded
from factory.observability import get_client  # noqa: F401  (re-exported for callers)
from factory.result import Err, Ok
from factory.provider_binding import agent_env_overrides  # noqa: E402  (also patched/imported here by callers)

# Re-exported: callers and tests reach these through factory.nodes._shared.
from factory.secrets.node_env import resolved_layer
from factory.nodes.gate_failure_patch import gate_failure  # noqa: F401
from factory.nodes.model_binding_record import ModelBinding, binding_record
from factory.nodes.model_env_requirements import catalog_env_overrides, require_model_config  # noqa: F401
from factory.nodes.phase_timing import timed  # noqa: F401
from factory.nodes.trace_spans import emit_gate_scores, update_agent_span, update_gate_span  # noqa: F401

logger = logging.getLogger(__name__)


def sanitize_recipe_param(text: str) -> str:
    """Strip characters that break PI YAML recipe template substitution.

    PI substitutes --params values into the recipe YAML before parsing,
    so bare newlines can break out of YAML block scalars.
    Replace newlines with spaces and strip leading/trailing whitespace.
    """
    return " ".join(text.splitlines()).strip()


def run_in_sandbox(
    cmd: list[str],
    cwd: str,
    container_id: str | None = None,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command inside the sandbox (docker exec) or locally with isolation.

    `timeout` bounds either mode: locally it raises subprocess.TimeoutExpired;
    in the sandbox the docker backend reaps the exec and reports exit 124.
    None keeps each backend's default (unbounded locally, 600s in docker).
    """
    if container_id:
        from factory.agent_workspace import exec_in_sandbox, CONTAINER_WORKSPACE
        return exec_in_sandbox(container_id, cmd, cwd=CONTAINER_WORKSPACE, timeout=timeout)
    from factory.isolation import get_isolation
    from factory.isolation.unix_user import UnixUserIsolation
    isolation = get_isolation()
    wrapped = isolation.wrap_command(cmd)
    # Point HOME at the workspace so the agent user's git/tool calls don't
    # try to read the host user's config files (which it can't access).
    # Point HOME at the parent of the repo dir so agent tool junk (Library/,
    # .local/, .pi/) lands outside the git tree and won't be staged by git add.
    env = {**os.environ, "HOME": os.path.dirname(cwd)} if isinstance(isolation, UnixUserIsolation) else None
    if timeout is None:
        return subprocess.run(wrapped, capture_output=True, text=True, cwd=cwd, env=env)
    # Not subprocess.run(timeout=): it kills only sudo and orphans the agent-user command.
    return run_bounded(wrapped, cwd=cwd, env=env, timeout=timeout)


def _claim_layer_contribution(
    source: str, overrides: dict[str, str], env: dict[str, str], sources: dict[str, str]
) -> None:
    """Merge one layer into env, labelling any key it supplies — in the same
    step that writes it, so the label can never drift from the merge."""
    env.update(overrides)
    for key in sources:
        if overrides.get(key):
            sources[key] = source


def _profile_overrides_or_raise(role: str) -> dict[str, str]:
    """A role whose provider lookup failed must stop the run: `{}` would let the
    run-wide env pick the engine for it (Silent Fallback)."""
    match agent_env_overrides(role):
        case Ok(overrides):
            return overrides
        case Err(error):
            from factory.cycle_provider_env import NonRetryableCycleError
            raise NonRetryableCycleError(f"could not resolve the provider for role {role!r}: {error}")


def resolve_model_binding(role: str, state, provider_env: dict[str, str]) -> ModelBinding:
    """Which model and provider this role runs on: run creds, then agent
    profile, then catalog — each applied by name so the winning layer is
    recorded as the merge happens, not inferred afterwards."""
    layers = (
        ("run_provider_env", provider_env),
        ("agent_profile", _profile_overrides_or_raise(role)),
        ("catalog", catalog_env_overrides(state)),
    )
    env: dict[str, str] = {}
    sources = {"PI_MODEL": "unset", "PI_PROVIDER": "unset"}
    for source, overrides in layers:
        _claim_layer_contribution(source, overrides, env, sources)
    return ModelBinding(
        env=env,
        model=env.get("PI_MODEL"),
        provider=env.get("PI_PROVIDER"),
        model_source=sources["PI_MODEL"],
        provider_source=sources["PI_PROVIDER"],
    )


def build_role_env(role: str, state) -> dict[str, str]:
    """Assemble the agent subprocess env for a role — run-scoped.

    Provider credentials travel with the run in state["provider_env"]; they are
    layered over the (never per-run-mutated) process env and under any per-role /
    catalog overrides. os.environ is a read-only base here — writing run creds
    into it was the Infected Core the PH3 re-scoping removed.
    """
    from factory.observability import agent_trace_env
    session_id = state.get("session_id") if hasattr(state, "get") else getattr(state, "session_id", None)
    provider_env = (
        state.get("provider_env") if hasattr(state, "get") else getattr(state, "provider_env", None)
    ) or {}
    binding = resolve_model_binding(role, state, provider_env)
    if hasattr(state, "resolved_model_binding"):
        state.resolved_model_binding = binding_record(binding.env, binding)
    return {
        **os.environ,
        **agent_trace_env(session_id=session_id),
        **resolved_layer(binding.env, f"role:{role}"),
    }


