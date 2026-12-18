"""Resolution seams for the env a node runs on.

Violation prevented: Infected Core. Nodes read refs from pins and the registry; this is the one place
they become values, and a failure is a NonRetryableCycleError so the run fails before the node starts.
"""
from __future__ import annotations

from factory.cycle_errors import NonRetryableCycleError
from factory.result import Err, Ok
from factory.secrets.chain import worker_secret_source
from factory.secrets.reference import PLATFORM_SECRETS, SECRET_NAME
from factory.secrets.resolution import resolve_env


def resolved_layer(env: dict[str, str], owner: str) -> dict[str, str]:
    """`env` with its refs replaced by this worker's values."""
    match resolve_env(env, worker_secret_source(), owner):
        case Ok(resolved):
            return resolved
        case Err(error):
            raise NonRetryableCycleError(error)


def declared_secret_env(declarations: object, owner: str) -> dict[str, str]:
    """Each declared `required_secrets[].name` as an env var `UPPER(name)` holding its value."""
    names = [d["name"] for d in declarations or [] if isinstance(d, dict) and _declares_worker_secret(d)]
    return resolved_layer({name.upper(): f"secret://{name}" for name in names}, owner)


def _declares_worker_secret(declaration: dict) -> bool:
    # Platform names are delivered as the sandbox's repo-narrowed GITHUB_TOKEN; minting them again here would be unscoped.
    name = str(declaration.get("name"))
    return bool(SECRET_NAME.match(name)) and name.lower() not in PLATFORM_SECRETS


def _node_declarations(config: dict) -> list:
    # Agent pins carry declarations under execution_environment; action nodes carry them top-level.
    environment = config.get("execution_environment") or {}
    return [*(config.get("required_secrets") or []), *(environment.get("required_secrets") or [])]


def resolved_node_layers(pinned: dict[str, str], config: dict, role: str) -> tuple[dict, dict, dict]:
    """The pinned provider layer, the node-config layer and the agent's declared secrets, all resolved."""
    owner = f"agent:{role}"
    config_env = resolved_layer(config.get("provider_env") or {}, owner)
    return resolved_layer(pinned, owner), config_env, declared_secret_env(_node_declarations(config), owner)
