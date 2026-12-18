"""Pre-flight: a run needing a secret this worker lacks fails before any sandbox exists.

Violation prevented: Black Box. Without it the run starts, burns a sandbox, and dies mid-node on
a missing key; here the error names every missing secret and the exact place to add it.
"""
from __future__ import annotations

from factory.cycle_errors import NonRetryableCycleError
from factory.github_app import _has_app_credentials, _pat_from_env, _resolve_prefix
from factory.result import Err, Ok
from factory.secrets.registry_names import registry_roles_in, registry_secret_names
from factory.secrets.chain import worker_secret_source
from factory.secrets.reference import PLATFORM_SECRETS, secret_names_in
from factory.secrets.source import SecretSource
from factory.worker_identity import worker_id


class MissingWorkerSecrets(NonRetryableCycleError):
    """The claimed run needs secret names the worker's store does not hold."""


def require_run_secrets(closure: dict, source: SecretSource, worker_id: str, registry_names: frozenset[str] = frozenset()) -> None:
    held = source.names() | (PLATFORM_SECRETS if github_identity_configured() else frozenset())
    missing = sorted((secret_names_in(closure) | registry_names) - held)
    if missing:
        raise MissingWorkerSecrets(_missing_message(missing, worker_id))


def require_secrets_held_by_this_worker(closure: dict) -> None:
    require_run_secrets(closure, worker_secret_source(), worker_id(), _registry_names_or_raise(closure))


def _registry_names_or_raise(closure: dict) -> frozenset[str]:
    from factory.provider_binding import _get_json
    match registry_secret_names(registry_roles_in(closure), _get_json):
        case Ok(names):
            return names
        case Err(error):
            raise NonRetryableCycleError(f"cannot check the secrets this run reads from the registry: {error}")


def github_identity_configured() -> bool:
    return _has_app_credentials(_resolve_prefix("primary")) or _pat_from_env() is not None


def _missing_message(missing: list[str], worker_id: str) -> str:
    example = missing[0].upper()
    return (
        f"run needs secret(s) {', '.join(missing)}, which worker {worker_id} does not have; "
        f"add {example}=… to the worker secrets file (FACTORY_SECRETS_FILE) or "
        f"FACTORY_SECRET_{example} to its env, then restart the worker"
    )
