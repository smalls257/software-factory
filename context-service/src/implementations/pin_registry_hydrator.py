"""Read-once pin closure hydration for Git-synced skills, prompts, plugins, and MCP servers."""

from __future__ import annotations

import contextlib
import json
import logging
from typing import Any

import asyncpg

from ..core.pin_resolver import RefNotFound

logger = logging.getLogger(__name__)

_QUERIES: dict[str, tuple[str, str, bool]] = {
    "skills": (
        "SELECT name, version, description, instructions, tools, files FROM skills WHERE namespace = $1 AND is_active = TRUE ORDER BY name ASC",
        "SELECT name, version, description, instructions, tools, files FROM skills WHERE namespace = $1 AND is_active = TRUE AND name = ANY($2::text[]) ORDER BY name ASC",
        True,
    ),
    "prompts": (
        "SELECT name, version, description, template FROM prompts WHERE namespace = $1 AND is_active = TRUE ORDER BY name ASC",
        "SELECT name, version, description, template FROM prompts WHERE namespace = $1 AND is_active = TRUE AND name = ANY($2::text[]) ORDER BY name ASC",
        True,
    ),
    "plugins": (
        "SELECT name, version, kind, description, manifest, files FROM plugins WHERE namespace = $1 AND enabled = TRUE ORDER BY name ASC",
        "SELECT name, version, kind, description, manifest, files FROM plugins WHERE namespace = $1 AND enabled = TRUE AND name = ANY($2::text[]) ORDER BY name ASC",
        True,
    ),
    "mcp_servers": (
        "SELECT name, description, transport, command, args, env_vars, url, headers FROM mcp_servers WHERE is_active = TRUE ORDER BY name ASC",
        "SELECT name, description, transport, command, args, env_vars, url, headers FROM mcp_servers WHERE is_active = TRUE AND name = ANY($1::text[]) ORDER BY name ASC",
        False,
    ),
}


class ArtifactNotResolvable(RefNotFound):
    """An agent asked for an artifact by name and no active row has it.

    Raised at cut time because a pin is immutable: a typo'd or deactivated name that was
    skipped here would run without the skill for the pin's whole life, and nothing reads
    warnings stored on a pin (Silent Fallback). Subclasses RefNotFound so the pins router
    already answers it with a 422.
    """

    def __init__(self, kind: str, missing_names: list[str], agent: str | None) -> None:
        self.kind, self.missing_names, self.agent = kind, missing_names, agent
        super().__init__(f"agent '{agent}' requests {kind} with no active match: {', '.join(missing_names)}")


def _requested_names(expanded: list[str]) -> list[str]:
    """Undo `_expand_names`: drop the `@`-less twin of each versioned request."""
    twins = {n.split("@", 1)[0] for n in expanded if "@" in n}
    return [n for n in expanded if n not in twins]


def _unresolved_names(expanded: list[str], rows: list[Any]) -> list[str]:
    found = {r["name"] for r in rows}
    return [n for n in _requested_names(expanded) if n not in found and n.split("@", 1)[0] not in found]


def _decode_json(value: Any, default: Any) -> Any:
    return default if value is None else (json.loads(value) if isinstance(value, str) else value)


def _expand_names(raw_names: list[str]) -> list[str]:
    names: set[str] = set()
    for item in raw_names:
        if (clean := item.strip()) and clean != "*":
            names.update((clean, clean.split("@", 1)[0]))
    return sorted(names)


def _parse_single_source(source: Any) -> tuple[list[str], bool]:
    if source == "*":
        return [], True
    if isinstance(source, str) and source.strip():
        return [source], False
    if isinstance(source, list):
        items = [e for e in source if isinstance(e, str) and e.strip() and e != "*"]
        return items, "*" in source
    if isinstance(source, dict):
        sub = source.get("names") if "names" in source else source.get("items")
        sub_names, sub_all = _parse_selector(sub)
        return sub_names, bool(sub_all or source.get("include_defaults") or source.get("use_defaults"))
    return [], False


def _parse_selector(raw: Any, extra: Any = None) -> tuple[list[str], bool]:
    items: list[str] = []
    use_defaults = False
    for source in (raw, extra):
        sub_items, sub_all = _parse_single_source(source)
        items.extend(sub_items)
        use_defaults = use_defaults or sub_all
    return _expand_names(items), use_defaults


def _node_selectors(config: dict, default_all: bool) -> dict[str, tuple[list[str], bool]]:
    skills_cfg = config.get("skills")
    nested = skills_cfg if isinstance(skills_cfg, dict) else {}
    node_all = default_all or bool(config.get("include_default_artifacts") or config.get("use_namespace_defaults") or config.get("include_defaults"))
    raw_map = {
        "skills": (skills_cfg, config.get("uses_skills")),
        "prompts": (config.get("prompts") or nested.get("prompts"), config.get("uses_prompts")),
        "plugins": (config.get("plugins") or nested.get("plugins"), None),
        "mcp_servers": (config.get("mcp_servers") or nested.get("mcp_servers"), None),
    }
    return {k: (names, all_flag or node_all) for k, (raw, extra) in raw_map.items() for names, all_flag in [_parse_selector(raw, extra)]}


async def _fetch_kind(conn, kind: str, namespace: str, names: list[str], fetch_all: bool, strict: bool) -> list[Any] | None:
    if not fetch_all and not names:
        return []
    all_sql, by_name_sql, scoped = _QUERIES[kind]
    ns_prefix = (namespace,) if scoped else ()
    sql, params = (all_sql, ns_prefix) if fetch_all else (by_name_sql, (*ns_prefix, names))
    tx = conn.transaction() if callable(getattr(conn, "transaction", None)) else contextlib.nullcontext()
    try:
        async with tx:
            return list(await conn.fetch(sql, *params))
    except asyncpg.UndefinedTableError:
        if strict:
            raise
        logger.debug("Artifact table missing in isolated DB; skipping hydration", extra={"kind": kind})
        return None


_FORMATTERS = {
    "skills": lambda r: {"name": r["name"], "version": int(r["version"]), "description": r["description"] or "",
                         "instructions": r["instructions"] or "", "tools": _decode_json(r["tools"], []),
                         "files": _decode_json(r.get("files"), [])},
    "prompts": lambda r: {"name": r["name"], "version": int(r["version"]), "description": r["description"] or "", "template": r["template"] or ""},
    "plugins": lambda r: {"name": r["name"], "version": str(r["version"]), "kind": r["kind"],
                          "description": r["description"] or "", "manifest": _decode_json(r["manifest"], {}),
                          "files": _decode_json(r.get("files"), [])},
    "mcp_servers": lambda r: {"name": r["name"], "description": r["description"] or "", "transport": r["transport"],
                              "command": r["command"], "args": _decode_json(r["args"], []), "env_vars": _decode_json(r["env_vars"], {}),
                              "url": r["url"], "headers": _decode_json(r["headers"], {})},
}


_MCP_TOOL_PREFIX = "mcp:"
_MCP_TOOL_SQL = (
    "SELECT s.name || '/' || t.name AS ref FROM tools t JOIN mcp_servers s ON s.id = t.server_id "
    "WHERE t.is_active = TRUE AND s.is_active = TRUE AND s.name || '/' || t.name = ANY($1::text[])"
)


def _declared_tools(config: dict) -> list[str]:
    skills = config.get("skills")
    tools = skills.get("tools") if isinstance(skills, dict) else None
    return [t for t in tools or [] if isinstance(t, str)]


async def _require_mcp_tools_active(conn, config: dict, agent: str | None) -> None:
    """Plain tool names pass through; an `mcp:<server>/<tool>` the registry cannot back fails the cut (C8).

    A pin is immutable, so an allow-list naming a tool that does not exist would silently shrink
    the agent's tools for the pin's whole life (Silent Fallback).
    """
    wanted = [t for t in _declared_tools(config) if t.startswith(_MCP_TOOL_PREFIX)]
    if not wanted:
        return
    refs = [t[len(_MCP_TOOL_PREFIX):] for t in wanted]
    found = {r["ref"] for r in await conn.fetch(_MCP_TOOL_SQL, refs)}
    missing = [t for t, ref in zip(wanted, refs) if ref not in found]
    if missing:
        raise ArtifactNotResolvable("tools", missing, agent)


async def _hydrate_agent_node(conn, namespace: str, node: dict, default_all: bool, strict: bool) -> dict:
    config = dict(node.get("config") or {})
    await _require_mcp_tools_active(conn, config, node.get("name"))
    node_strict = strict or bool(config.get("require_artifacts"))
    sel = _node_selectors(config, default_all)
    logger.debug("Hydrating closure agent node", extra={"namespace": namespace, "node": node.get("name")})
    fetched: dict[str, list[dict[str, Any]]] = {}
    for kind in ("skills", "prompts", "plugins", "mcp_servers"):
        rows = await _fetch_kind(conn, kind, namespace, *sel[kind], node_strict)
        if rows is None:
            return node
        missing = [] if sel[kind][1] else _unresolved_names(sel[kind][0], rows)
        if missing:
            raise ArtifactNotResolvable(kind, missing, node.get("name"))
        fetched[kind] = [_FORMATTERS[kind](r) for r in rows]
    resolved: dict[str, Any] = {"skills_docs": fetched["skills"], "mcp_servers": fetched["mcp_servers"], "plugins": fetched["plugins"]}
    if fetched["prompts"]:
        resolved["prompts"] = fetched["prompts"]
    return {**node, "config": {**config, "resolved_artifacts": resolved}} if any(resolved.values()) else node


async def hydrate_closure_artifacts(
    conn, namespace: str, closure: dict, *, loop_version: dict | None = None, require_artifacts: bool = False,
) -> dict:
    """Attach active Git-synced artifacts and execution_mode inside cut_pin's transaction."""
    if not isinstance(closure, dict):
        return closure
    default_all = bool(closure.get("include_default_artifacts") or (loop_version or {}).get("include_default_artifacts"))
    nodes: list[dict] = []
    for node in closure.get("nodes") or []:
        if node.get("kind") == "agent":
            nodes.append(await _hydrate_agent_node(conn, namespace, node, default_all, require_artifacts))
        elif node.get("kind") == "loop" and isinstance(node.get("closure"), dict):
            sub = await hydrate_closure_artifacts(conn, namespace, node["closure"], require_artifacts=require_artifacts)
            nodes.append({**node, "closure": sub})
        else:
            nodes.append(node)
    hydrated = {**closure, "nodes": nodes}
    mode = closure.get("execution_mode") or (loop_version or {}).get("execution_mode") or ((loop_version or {}).get("graph") or {}).get("execution_mode")
    if mode:
        hydrated["execution_mode"] = mode
    return hydrated
