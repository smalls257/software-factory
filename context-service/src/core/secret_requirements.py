"""Which worker secrets a closure (or the whole registry) needs, by name only.

Violation prevented: Black Box. Without this list nothing outside the worker
knows which secrets a run needs until the run fails halfway. Names and the
place that asked for them are the whole output; no value is ever read here.
"""
from __future__ import annotations

from typing import Iterable

from .secret_refs import parse_secret_ref, secret_names_in


def closure_secret_requirements(closure: dict, loop_declared: Iterable[dict] = (), loop_label: str = "loop") -> list[dict]:
    """`[{name, declared_by}]` sorted by name; `declared_by` says which node and env key asked."""
    found: dict[str, set[str]] = {}
    _walk_closure(closure, found, loop_label)
    for name in secret_names_in({"required_secrets": list(loop_declared)}):
        found.setdefault(name, set()).add(loop_label)
    return [{"name": n, "declared_by": sorted(found[n])} for n in sorted(found)]


def registry_secret_requirements(providers=(), mcp_servers=(), agents=(), loops=(), catalog_nodes=()) -> list[dict]:
    """Every name the active registry declares, deduped by canonical name, for GET /secret-requirements."""
    found: dict[str, list[dict]] = {}
    for kind, owners in (("provider", providers), ("mcp", mcp_servers), ("agent", agents), ("loop", loops), ("action", catalog_nodes)):
        for owner in owners:
            for name, env_key in _registry_names(kind, owner):
                found.setdefault(name, []).append(_declarer(kind, owner, env_key))
    return [{"name": n, "declared_by": found[n]} for n in sorted(found)]


def _walk_closure(closure: dict, found: dict, loop_label: str) -> None:
    rest = {k: v for k, v in closure.items() if k not in ("nodes", "required_secrets")}
    _add_all(found, secret_names_in(rest), loop_label)
    for node in closure.get("nodes") or []:
        if isinstance(node.get("closure"), dict):
            _walk_closure(node["closure"], found, f"loop:{node.get('name')}@{node.get('version')}")
        else:
            _walk_node(node, found)


def _walk_node(node: dict, found: dict) -> None:
    label = f"{node.get('kind')}:{node.get('name')}@{node.get('version')}"
    config = dict(node.get("config") or {})
    provider = config.pop("resolved_provider", None)
    artifacts = dict(config.get("resolved_artifacts") or {})
    mcp_servers = artifacts.pop("mcp_servers", None)
    _add_provider(found, provider)
    for server in mcp_servers or []:
        _add_env(found, f"mcp:{server.get('name')}", {**server.get("env_vars", {}), **server.get("headers", {})})
    _add_all(found, secret_names_in({**config, "resolved_artifacts": artifacts}), label)


def _add_provider(found: dict, provider: object) -> None:
    if not isinstance(provider, dict):
        return
    label = f"provider:{provider.get('id')}"
    _add_env(found, label, provider.get("env_vars"))
    for block in (provider.get("engines") or {}).values():
        _add_env(found, label, block.get("env_vars") if isinstance(block, dict) else None)


def _add_env(found: dict, label: str, env: object) -> None:
    for key, value in (env or {}).items():
        if (name := _safe_ref(value)) is not None:
            found.setdefault(name, set()).add(f"{label}#{key}")


def _add_all(found: dict, names: Iterable[str], label: str) -> None:
    for name in names:
        found.setdefault(name, set()).add(label)


def _safe_ref(value: object) -> str | None:
    try:
        return parse_secret_ref(value)
    except ValueError:
        return None


def _registry_names(kind: str, owner: dict) -> list[tuple[str, str | None]]:
    if kind == "provider":
        return _env_names(owner.get("env_vars"), *(b.get("env_vars") for b in (owner.get("engines") or {}).values() if isinstance(b, dict)))
    if kind == "mcp":
        return _env_names(owner.get("env_vars"), owner.get("headers"))
    declared = _declared_list(kind, owner)
    return [(n, None) for n in sorted(secret_names_in({"required_secrets": declared}))]


def _env_names(*envs: object) -> list[tuple[str, str]]:
    return [(name, key) for env in envs for key, value in (env or {}).items() if (name := _safe_ref(value))]


def _declared_list(kind: str, owner: dict) -> list:
    if kind == "agent":
        return (owner.get("execution_environment") or {}).get("required_secrets") or []
    if kind == "loop":
        return (owner.get("graph") or {}).get("required_secrets") or []
    return owner.get("required_secrets") or []


def _declarer(kind: str, owner: dict, env_key: str | None) -> dict:
    declarer = {"kind": kind, "id": owner.get("id") if kind == "provider" else owner.get("name")}
    return {**declarer, "env_key": env_key} if env_key else declarer


