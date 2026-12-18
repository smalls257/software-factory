"""How stored environment maps are shown: references only, never a literal.

Violation prevented: Leaky Narrative. Masking happens in one function on the way
out, so no router has to remember it. This is defense in depth against rows
written around the API (direct SQL); writes already refuse literals, and
migration 061 guarantees none remain at boot.
"""
from __future__ import annotations

import re

from .env_allowlist import unlisted_literal_problem
from .secret_refs import SECRET_NAME, parse_secret_ref, secret_literal_problem

_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_MAX_NAME = 64


def generated_secret_name(owner: str, env_key: str) -> str:
    """`<owner>_<env_key>` lowercased, so the name says where the value came from (M2).

    Migration 060 computes the same name in SQL; change both together.
    """
    name = _NON_ALNUM.sub("_", f"{owner}_{env_key}".lower()).strip("_")
    name = name if name[:1].isalpha() else f"s_{name}"
    return name[:_MAX_NAME].rstrip("_")


def env_literal_problem(env: object) -> str | None:
    """The first reason a stored env/header map may not be written, naming the key only."""
    if not isinstance(env, dict):
        return None
    problems = (secret_literal_problem(str(k), v) or unlisted_literal_problem(str(k), v) for k, v in env.items())
    return next((p for p in problems if p), None)


def declaration_problem(declared: object) -> str | None:
    """Why a `required_secrets` declaration list is unusable, or None. Names only, as the worker reads them."""
    if declared is None:
        return None
    if not isinstance(declared, list):
        return "required_secrets must be a list of {name, description}"
    names = [d.get("name") if isinstance(d, dict) else d for d in declared]
    bad = [n for n in names if not (isinstance(n, str) and SECRET_NAME.match(n))]
    return f"required_secrets name {bad[0]!r} must match [A-Za-z][A-Za-z0-9_]{{0,63}}" if bad else None


def execution_environment_problem(environment: object, path: str = "execution_environment") -> str | None:
    """The first literal secret anywhere in an agent's execution environment, naming its key only."""
    if isinstance(environment, list):
        return next(filter(None, (execution_environment_problem(item, path) for item in environment)), None)
    if not isinstance(environment, dict):
        return None
    for key, value in environment.items():
        problem = secret_literal_problem(str(key), value) or execution_environment_problem(value, f"{path}.{key}")
        if problem:
            return problem
    return None


def present_env(owner_kind: str, owner_id: str, env: dict) -> dict:
    """The env map with every secret-shaped literal replaced by the ref its export would carry."""
    owner = f"mcp_{owner_id}" if owner_kind == "mcp" else owner_id
    return {k: _shown(owner, k, v) for k, v in (env or {}).items()}


def present_engines(provider_id: str, engines: dict) -> dict:
    """Provider engine blocks with each block's env_vars presented like the provider's own."""
    return {eid: _present_engine(provider_id, eid, block) for eid, block in (engines or {}).items()}


def secret_refs_of(env: dict) -> list[dict]:
    """`[{env_key, name}]` for every `secret://` value, in env order."""
    refs = ((k, _ref_or_none(v)) for k, v in (env or {}).items())
    return [{"env_key": k, "name": name} for k, name in refs if name]


def present_closure(node: object) -> object:
    """A closure with provider and MCP records presented like their own read APIs: anyone who can GET an
    immutable pin reads it, so it is cleaned on the way out even though a cut copies only references."""
    if isinstance(node, list):
        return [present_closure(item) for item in node]
    if not isinstance(node, dict):
        return node
    cleaned = {k: present_closure(v) for k, v in node.items()}
    if "agent_provider" in cleaned and "env_vars" in cleaned:
        return _present_provider_record(cleaned)
    if "transport" in cleaned and "name" in cleaned and ("env_vars" in cleaned or "headers" in cleaned):
        return _present_mcp_record(cleaned)
    return cleaned


def _present_provider_record(record: dict) -> dict:
    shown = {**record, "env_vars": present_env("provider", str(record.get("id")), record["env_vars"])}
    return {**shown, "engines": present_engines(str(record.get("id")), record.get("engines") or {})}


def _present_mcp_record(record: dict) -> dict:
    name = str(record["name"])
    return {**record, "env_vars": present_env("mcp", name, record.get("env_vars") or {}),
            "headers": present_env("mcp", name, record.get("headers") or {})}


def without_secret_refs(env: dict) -> dict:
    """Entries that are not references. Discovery runs in the control plane, which holds no secret
    values, so it must not hand a server the literal text `secret://name` as if it were a credential."""
    return {k: v for k, v in (env or {}).items() if _ref_or_none(v) is None}


def _present_engine(provider_id: str, engine_id: str, block: object) -> object:
    if not isinstance(block, dict) or not isinstance(block.get("env_vars"), dict):
        return block
    shown = present_env("provider", f"{provider_id}_{engine_id}", block["env_vars"])
    return {**block, "env_vars": shown}


def _shown(owner: str, key: str, value: object) -> object:
    if secret_literal_problem(key, value) is None:
        return value
    return f"secret://{generated_secret_name(owner, key)}"


def _ref_or_none(value: object) -> str | None:
    try:
        return parse_secret_ref(value)
    except ValueError:
        return None
