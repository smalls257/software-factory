"""Per-agent provider binding from the pinned closure, and the context-service lookups behind it.

Violation prevented: Distributed Monolith (one run-wide env deciding every node's engine) and
Silent Fallback (a failed lookup returning `{}` so another layer's engine runs instead). A node
with a pinned provider reads that record and nothing run-wide; a lookup that fails is an `Err`.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping

import httpx

from factory.engines.selection import ENGINE_ENV_KEYS, ENGINE_STAMP_KEY
from factory.engines.types import EngineName
from factory.result import Err, Ok, Result

# Re-exported: callers and tests reach these through factory.provider_binding.
from factory.closure_provider_checks import (  # noqa: F401
    _engine_block_env, closure_agent_nodes, closure_egress_hosts, node_config_of_closure_node,
)
from factory.provider_env_records import (  # noqa: F401
    _env_from_provider_dict, _layered_engine_env, _model_context_window, _stamped_env, engine_env,
    pin_requeue_hint, pinned_provider_env,
)

logger = logging.getLogger(__name__)
_LOOKUP_TIMEOUT_SECONDS = 5.0


def node_base_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The worker env minus ambient provider keys and every worker credential.

    A worker GITHUB_TOKEN/GH_TOKEN would override the run's repo-narrowed sandbox token, and
    App keys or API secrets have no business in an agent process.
    """
    from factory.cycle_provider_env import _AMBIENT_PI_KEYS
    from factory.secrets.credential_keys import is_worker_credential_key
    dropped = _AMBIENT_PI_KEYS | ENGINE_ENV_KEYS
    return {k: v for k, v in environ.items() if k not in dropped and not is_worker_credential_key(k)}


def _get_json(path: str) -> Result[dict | None]:
    """GET from context-service. 404 is `Ok(None)` (nothing there); any other failure is `Err`."""
    from factory._context_service_auth import context_service_auth_headers
    from factory.config import context_service_url
    try:
        resp = httpx.get(
            f"{context_service_url()}{path}", timeout=_LOOKUP_TIMEOUT_SECONDS,
            headers=context_service_auth_headers(),
        )
    except httpx.HTTPError as exc:
        return Err(f"GET {path} failed: {exc!r}")
    if resp.status_code == 404:
        return Ok(None)
    if resp.status_code != 200:
        return Err(f"GET {path} returned HTTP {resp.status_code}")
    return Ok(resp.json())


def resolve_model_binding_env(binding: dict | None) -> Result[dict[str, str]]:
    """Resolve a {provider_id, model} binding via GET /providers/{provider_id}."""
    if not isinstance(binding, dict):
        return Ok({})
    model, provider_id = binding.get("model"), binding.get("provider_id")
    if not provider_id:
        return Ok({"PI_MODEL": model} if model else {})
    match _get_json(f"/providers/{provider_id}"):
        case Ok(None):
            logger.debug("provider not found id=%s", provider_id)
            return Ok({})
        case Ok(provider):
            return Ok(_env_from_provider_dict(provider, model))
        case Err() as failure:
            return failure


def role_engine_env(role: str, engine: EngineName) -> Result[dict[str, str]]:
    """A role's provider variables for one engine: common ones, then that engine's block, stamped."""
    match _role_provider(role):
        case Ok((provider, model)):
            node = {"node_name": role, "resolved_provider": provider, "model": model}
            return _stamped(engine_env(node, engine), engine)
        case Err() as failure:
            return failure


def _stamped(result: Result[dict[str, str]], engine: EngineName) -> Result[dict[str, str]]:
    match result:
        case Ok(env):
            return Ok({**env, ENGINE_STAMP_KEY: engine})
        case Err() as failure:
            return failure


def _role_provider(role: str) -> Result[tuple[dict, str | None]]:
    """The provider record and model a role is bound to, from the registry's binding endpoint."""
    match _get_json(f"/agents/{role}/model-binding"):
        case Ok(binding) if binding and binding.get("provider"):
            return Ok((binding["provider"], binding.get("model")))
        case Err() as failure:
            return failure
    return Err(f"role {role!r} is bound to no provider")


def _definition_env_overrides(role: str) -> Result[dict[str, str]]:
    """Fetch GET /agent-definitions/{role} and resolve its model_binding provider."""
    match _get_json(f"/agent-definitions/{role}"):
        case Ok(None):
            return Ok({})
        case Ok(definition):
            return resolve_model_binding_env(definition.get("model_binding"))
        case Err() as failure:
            return failure


def agent_env_overrides(role: str) -> Result[dict[str, str]]:
    """PI env overrides for a role: /agents/{role} when it carries a provider, else its definition."""
    match _get_json(f"/agents/{role}"):
        case Err() as failure:
            return failure
        case Ok(profile) if profile:
            overrides = _env_from_provider_dict(profile.get("provider") or {}, profile.get("model"))
            if overrides:
                return Ok(overrides)
    return _definition_env_overrides(role)
