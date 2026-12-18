"""Turns `secret://<name>` refs into values at the last moment before an env reaches a process.

Violation prevented: Leaky Narrative. Everything upstream (pins, state, checkpoints) carries names;
only the env handed to a sandbox or agent holds values, and errors name the owner and key, never a value.
"""
from __future__ import annotations

from collections.abc import Callable

from factory.result import Err, Ok, Result
from factory.secrets.reference import PLATFORM_SECRETS, parse_secret_ref, secret_literal_problem
from factory.secrets.source import SecretSource


def _no_platform_identity() -> str:
    raise RuntimeError("no GitHub identity registered; the worker registers one at startup")


# Injected, not imported: github_app pulls httpx, and this module is reachable from the composition core.
_platform_token: Callable[[], str] = _no_platform_identity


def set_platform_token_provider(provider: Callable[[], str]) -> None:
    global _platform_token
    _platform_token = provider


def resolve_env(env: dict[str, str], source: SecretSource, owner: str) -> Result[dict[str, str]]:
    """`env` with each ref replaced by its value. A missing ref or a literal secret is an Err."""
    resolved: dict[str, str] = {}
    for key, value in env.items():
        match _resolve_value(key, value, source, owner):
            case Ok(resolved_value):
                resolved[key] = resolved_value
            case Err(error):
                return Err(error)
    return Ok(resolved)


def read_secret(name: str, source: SecretSource) -> Result[str]:
    """One secret by canonical name; platform names come from the worker's GitHub identity."""
    if name not in PLATFORM_SECRETS:
        return source.read(name)
    try:
        return Ok(_platform_token())
    except (RuntimeError, OSError) as exc:
        return Err(f"platform secret {name} is unavailable: {type(exc).__name__}: {exc}")


def _resolve_value(key: str, value: str, source: SecretSource, owner: str) -> Result[str]:
    try:
        name = parse_secret_ref(value)
    except ValueError as exc:
        return Err(f"{owner}: {key}: {exc}")
    if name is None:
        problem = secret_literal_problem(key, value)
        return Ok(value) if problem is None else Err(f"{owner}: {problem}")
    match read_secret(name, source):
        case Ok(secret):
            return Ok(secret)
        case Err(error):
            return Err(f"{owner}: {key} needs secret {name}: {error}")
