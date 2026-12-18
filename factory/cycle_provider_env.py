"""Run-scoped provider environment discovery and egress allowlist checks."""

from __future__ import annotations

import os

from factory.agent_workspace._envelope import build_egress_allowlist
from factory.cycle_errors import NonRetryableCycleError
from factory.cycle_input import LoopCycleInput
from factory.engines.selection import env_selects_cli
from factory.result import Err, Ok
from factory.provider_binding import (
    closure_agent_nodes, closure_egress_hosts, node_config_of_closure_node, pin_requeue_hint, pinned_provider_env,
)

PROVIDER_INDICATOR_KEYS = frozenset({
    "PI_BASE_URL",
    "OPENAI_HOST",
    "OPENAI_BASE_URL",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
})

# Stripped from a pinned node's inherited worker env, so a node never runs on a key it was not pinned to.
_AMBIENT_PI_KEYS = frozenset({
    *PROVIDER_INDICATOR_KEYS,
    "PI_MODEL",
    "PI_PROVIDER",
    "PI_CONTEXT_WINDOW",
    "FACTORY_AUTH_MODE",
    "FACTORY_AGENT_BACKEND",
})


def _has_provider_config(env: dict[str, str] | None) -> bool:
    if not env:
        return False
    if PROVIDER_INDICATOR_KEYS & env.keys():
        return True
    return (
        env.get("FACTORY_AUTH_MODE", "").strip().lower() == "ambient_sso"
        or bool(env.get("PI_PROVIDER", "").strip())
        or env_selects_cli(env)
    )


def reject_missing_provider_env(provider_env_vars: dict[str, str] | None) -> None:
    """Fail loudly before building state when no provider credentials arrived."""
    if _has_provider_config(provider_env_vars):
        return
    raise NonRetryableCycleError(
        "No provider env vars arrived for the coder role. Either the role is "
        "genuinely unconfigured in context-service, or the orchestrator failed "
        "to retrieve its config (e.g. a context-service error) — check "
        "context-service health and orchestrator logs first. If the role is "
        "genuinely unconfigured, set a provider and its env vars (e.g. "
        "PI_BASE_URL + OPENAI_API_KEY) on the coder role before queuing tasks."
    )


def resolve_provider_env(
    provider_env_vars: dict[str, str] | None,
    model: str | None = None,
    redis_url: str | None = None,
    context_service_url: str | None = None,
) -> dict[str, str]:
    """Assemble run-scoped provider credentials without mutating os.environ."""
    reject_missing_provider_env(provider_env_vars)
    provider_env = dict(provider_env_vars or {})
    if model:
        provider_env["PI_MODEL"] = model
    if redis_url:
        os.environ.setdefault("FACTORY_REDIS_URL", redis_url)
    if context_service_url:
        os.environ.setdefault("FACTORY_CONTEXT_SERVICE_URL", context_service_url)
    return provider_env


def _pinned_env_of_first_agent(closure: dict) -> dict[str, str] | None:
    """The first agent's own pinned env; None when the closure has no agent node."""
    agents = closure_agent_nodes(closure)
    if not agents:
        return None
    node_config = node_config_of_closure_node(agents[0])
    match pinned_provider_env(node_config):
        case Ok(env):
            return env
        case Err(error):
            raise NonRetryableCycleError(f"{error}. {pin_requeue_hint(node_config)}")


def discover_provider_env(inp: LoopCycleInput) -> dict[str, str]:
    """Resolve provider env from cycle input, the first agent's pinned provider, or worker env."""
    if inp.ProviderEnvVars is not None:
        return dict(inp.ProviderEnvVars)
    return _pinned_env_of_first_agent(inp.Closure) or {}


def resolve_egress_allowlist(provider_env: dict[str, str], closure: dict | None = None) -> list[str]:
    """Sandbox egress allowlist: the run's provider host plus every pinned agent provider's host."""
    try:
        hosts = build_egress_allowlist(provider_env)
        return sorted({*hosts, *closure_egress_hosts(closure or {})})
    except ValueError as exc:
        raise NonRetryableCycleError(
            f"Provider egress host is not usable: {exc}. Fix the provider's "
            "base URL in context-service before queuing tasks."
        ) from exc
