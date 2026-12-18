"""Model/provider settings a catalog node supplies, and the check that a role has them.

Prevents a Silent Fallback: a role with no model or provider stops the run with a
named error instead of starting an agent that cannot answer.
"""

from __future__ import annotations

from factory.engines.selection import env_selects_cli


def catalog_env_overrides(state) -> dict[str, str]:
    """Return PI_MODEL/PI_PROVIDER from catalog node config stored in state.

    Catalog node config wins over role-profile defaults — applied last in the
    env merge so it takes precedence over agent_env_overrides.
    """
    overrides: dict[str, str] = {}
    model = state.get("catalog_model") if hasattr(state, "get") else getattr(state, "catalog_model", None)
    provider_id = state.get("catalog_provider_id") if hasattr(state, "get") else getattr(state, "catalog_provider_id", None)
    if model:
        overrides["PI_MODEL"] = model
    if provider_id:
        overrides["PI_PROVIDER"] = provider_id
    return overrides


def _inherits_ambient_login(env: dict[str, str]) -> bool:
    auth_mode = str(env.get("FACTORY_AUTH_MODE") or "").strip().lower()
    return env_selects_cli(env) or auth_mode == "ambient_sso"


def require_model_config(env: dict[str, str], role: str) -> None:
    """Fail loudly if PI_MODEL / PI_PROVIDER are missing for this role.

    CLI-engine and ambient Enterprise SSO runs inherit credentials and optional
    default model selection from the CLI's own login, without API keys.
    """
    if _inherits_ambient_login(env):
        return
    missing = [k for k in ("PI_MODEL", "PI_PROVIDER") if not env.get(k)]
    if missing:
        raise RuntimeError(
            f"{role} node missing required env: {', '.join(missing)} "
            f"(set catalog node model/provider or configure role profile)"
        )
