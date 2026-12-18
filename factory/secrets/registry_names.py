"""Secret names a run reads from the registry at node time, not from its pinned closure.

Violation prevented: Black Box. The risk scorer resolves its provider from the registry when it runs,
so a name only the registry holds would otherwise surface after a sandbox and a PR already exist.
"""
from __future__ import annotations

from collections.abc import Callable

from factory.result import Err, Ok, Result

Fetch = Callable[[str], Result[dict | None]]

# Nodes whose agent role is bound through the registry rather than pinned in the closure.
REGISTRY_BOUND_ROLES = {"score_pull_request_risk": "pull_request_risk_scorer"}


def registry_roles_in(closure: dict) -> frozenset[str]:
    roles = {REGISTRY_BOUND_ROLES[n["name"]] for n in closure.get("nodes") or [] if n.get("name") in REGISTRY_BOUND_ROLES}
    nested = (registry_roles_in(n["closure"]) for n in closure.get("nodes") or [] if isinstance(n.get("closure"), dict))
    return frozenset(roles).union(*nested)


def registry_secret_names(roles: frozenset[str], fetch: Fetch) -> Result[frozenset[str]]:
    """Names in every provider record the roles can resolve to; a failed lookup is an Err, never an empty set."""
    from factory.secrets.reference import secret_names_in
    names: frozenset[str] = frozenset()
    for role in sorted(roles):
        match _role_providers(role, fetch):
            case Ok(providers):
                names |= secret_names_in(providers)
            case Err() as failure:
                return failure
    return Ok(names)


def _role_providers(role: str, fetch: Fetch) -> Result[list]:
    providers: list = []
    for path, pick in ((f"/agents/{role}/model-binding", "provider"), (f"/agents/{role}", "provider")):
        match fetch(path):
            case Ok(record) if record:
                providers.append(record.get(pick))
            case Err() as failure:
                return failure
    return Ok(providers)
