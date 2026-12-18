"""Hands an action the secrets it declares, and keeps them out of everything that is saved."""

from __future__ import annotations

from typing import Any

from factory.result import Err, Ok
from factory.secrets.chain import worker_secret_source
from factory.secrets.resolution import read_secret
from factory.state import FactoryState


def with_declared_secrets(state: FactoryState, config: dict) -> FactoryState:
    """Put each declared secret the platform can supply where the action reads it.

    One it cannot supply fails the run here, naming it: an action that runs without a secret it declared
    fails later with an error that points away from the cause.
    """
    names = [secret["name"] for secret in config.get("required_secrets") or []]
    if not names:
        return state
    secrets = {name: _fetch(name) for name in names}
    return state.model_copy(update={"lifecycle_context": {**(state.lifecycle_context or {}), "secrets": secrets}})


def without_secrets(patch: dict[str, Any] | None) -> dict[str, Any] | None:
    """The patch is checkpointed to the database and shown to people."""
    context = (patch or {}).get("lifecycle_context")
    if not isinstance(context, dict) or "secrets" not in context:
        return patch
    return {**patch, "lifecycle_context": {k: v for k, v in context.items() if k != "secrets"}}


def _fetch(name: str) -> str:
    # Pre-flight already proved the worker holds every declared name, so an Err here is an operational fault.
    match read_secret(name.lower(), worker_secret_source()):
        case Ok(value):
            return value
        case Err(error):
            raise RuntimeError(f"declared secret {name} could not be read: {error}")
