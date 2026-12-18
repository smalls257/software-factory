"""The secret-bearing part of a sandbox's env: the run's provider env and the loop's declared secrets, resolved.

Violation prevented: Leaky Narrative. State and checkpoints keep the refs; only the env handed to
create_sandbox holds values, and it is built here, in one place.
"""
from __future__ import annotations

from factory.secrets.node_env import declared_secret_env, resolved_layer

_LOOP_SCOPE_PREFIX = "loop:"


def sandbox_secret_env(provider_env: dict[str, str], closure: dict) -> dict[str, str]:
    return {**resolved_layer(provider_env, "run provider env"), **_loop_declared_env(closure)}


def _loop_declared_env(closure: dict) -> dict[str, str]:
    # Loop scope covers the whole sandbox, like Codespaces repo secrets; agent-declared names stay in that agent's node env.
    declared = [r for r in closure.get("required_secrets") or [] if _declared_by_loop(r)]
    return declared_secret_env(declared, "loop")


def _declared_by_loop(requirement: object) -> bool:
    sources = requirement.get("declared_by") if isinstance(requirement, dict) else None
    return any(str(s).startswith(_LOOP_SCOPE_PREFIX) for s in sources or [])
