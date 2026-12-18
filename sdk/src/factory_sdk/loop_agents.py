"""Which exact agent versions a Loop will pin, walking nested Loops.

A run pins `agent:name@version` refs, `loop:name@version` children and `${slot}`
placeholders whose default names a child Loop (`name@version`, no kind prefix).
"""
from __future__ import annotations

import re

from factory_sdk.registry import Fetch

_SLOT = re.compile(r"^\$\{([^}]+)\}$")
_VERSIONED = re.compile(r"^(?:(agent|loop|action|gate):)?([^@:\s]+)@(\d+)$")


class LoopUnreadable(Exception):
    """The registry has no readable Loop of that name."""


def pinned_agents(fetch: Fetch, loop_name: str) -> list[tuple[str, int]]:
    """Distinct (agent, version) pairs reachable from the latest `loop_name`."""
    found: dict[tuple[str, int], None] = {}
    _walk(fetch, loop_name, None, set(), found)
    return list(found)


def _walk(fetch: Fetch, name: str, version: int | None, seen: set, found: dict) -> None:
    if (name, version) in seen:
        return
    seen.add((name, version))
    loop = _read_loop(fetch, name, version)
    for kind, ref_name, ref_version in _refs(loop):
        if kind == "agent":
            found[(ref_name, ref_version)] = None
        elif kind == "loop":
            _walk(fetch, ref_name, ref_version, seen, found)


def _read_loop(fetch: Fetch, name: str, version: int | None) -> dict:
    reply = fetch(f"/loops/{name}", {"version": version} if version else None)
    if reply is None or reply.status != 200:
        raise LoopUnreadable(f"loop '{name}' could not be read from the registry")
    return reply.body


def _refs(loop: dict) -> list[tuple[str, str, int]]:
    defaults = _slot_defaults(loop.get("params"))
    graph = loop.get("graph") or {}
    raw = [n["ref"] if isinstance(n, dict) else n for n in graph.get("nodes", [])]
    raw += [life["ref"] for phase in graph.get("phases", []) for life in phase.get("lifecycles", [])]
    return [parsed for ref in raw if (parsed := _parse(ref, defaults))]


def _slot_defaults(params) -> dict[str, str]:
    return {p["name"]: p["default"] for p in params or [] if isinstance(p, dict) and p.get("default")}


def _parse(ref: str, defaults: dict[str, str]) -> tuple[str, str, int] | None:
    slot = _SLOT.match(ref)
    if slot:
        ref = defaults.get(slot.group(1), "")
    matched = _VERSIONED.match(ref)
    if not matched:
        return None
    # A bare `name@N` is a lifecycle slot value, which is always a Loop.
    return matched.group(1) or "loop", matched.group(2), int(matched.group(3))
