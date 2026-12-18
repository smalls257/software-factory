"""Read the definitions a pin's closure references, inside the pin transaction's own connection.

Split from pin_repository so the repository stays the transaction and the hash, and this module is
the only place that knows how agents, loop versions and catalog nodes are fetched and curated.
"""
import json

from src.core.pin_resolver import RefNotFound, parse_ref, substitute_slot_refs, top_level_refs

# Row facts, not content — must never participate in a closure's identity, or
# an unrelated write to the row (an updated_at bump, an is_active toggle)
# would mint a new pin for semantically identical content. Same exclusion
# concept as factory/composition/agent_derivation.canonical_json's
# _NON_CONTENT_KEYS, applied to every fetch path that builds a leaf `config`
# (see _curate_config) rather than just the agent one — a hash that only
# curates one of three leaf kinds is not curated at all.
_NON_CONTENT_KEYS = frozenset({"derived_from", "id", "created_at", "updated_at", "is_active"})


def cache_fetch(cache: dict):
    def fetch(kind: str, name: str, version: int) -> dict:
        ref = f"{kind}:{name}@{version}"
        if ref not in cache:
            raise RefNotFound(f"{name}@{version}")
        return cache[ref]

    return fetch


async def warm_cache(conn, namespace: str, loop_version: dict, bound_params: dict, cache: dict, seen_loops: set) -> None:
    """Pre-fetch every definition resolve_closure will read, inside one transaction.

    Cycle and depth rejection stay in resolve_closure; the `ref in cache` check only stops this pass looping."""
    graph = substitute_slot_refs(loop_version.get("graph") or {}, loop_version.get("params"), bound_params)
    for ref in top_level_refs(graph):
        if ref in cache:
            continue
        kind, name, version = parse_ref(ref)
        definition = await _fetch_definition(conn, namespace, kind, name, version)
        cache[ref] = definition
        if kind == "loop" and ref not in seen_loops:
            seen_loops.add(ref)
            await warm_cache(conn, namespace, definition, bound_params, cache, seen_loops)


async def _fetch_definition(conn, namespace: str, kind: str, name: str, version: int) -> dict:
    if kind == "agent":
        return await _fetch_agent(conn, namespace, name, version)
    if kind == "loop":
        return await _fetch_loop_version(conn, namespace, name, version)
    return await _fetch_catalog_node_version(conn, name, version)


async def _fetch_agent(conn, namespace: str, name: str, version: int) -> dict:
    row = await conn.fetchrow(
        "SELECT * FROM agents WHERE namespace = $1 AND name = $2 AND version = $3",
        namespace, name, version,
    )
    if row is None:
        raise RefNotFound(f"{name}@{version}")
    return {"config": _curate_config(dict(row))}


_LOOP_VERSION_SQL = """
    SELECT lv.* FROM loop_versions lv JOIN loops l ON l.id = lv.loop_id
    WHERE l.namespace = $1 AND l.name = $2 AND lv.version = $3
"""


async def _fetch_loop_version(conn, namespace: str, name: str, version: int) -> dict:
    row = await conn.fetchrow(_LOOP_VERSION_SQL, namespace, name, version)
    if row is None:
        raise RefNotFound(f"{name}@{version}")
    return _decode_loop_jsonb(dict(row))


def _decode_loop_jsonb(decoded: dict) -> dict:
    # asyncpg returns JSONB as raw str without a codec. A raw `outputs` string makes `list(outputs)` on
    # nested loops split into single characters, and a raw `repeat_config` breaks `.get("max_cycles")`.
    for col in ("graph", "params", "outputs", "repeat_config"):
        val = decoded.get(col)
        decoded[col] = json.loads(val) if isinstance(val, str) else val
    return decoded


async def _fetch_catalog_node_version(conn, name: str, version: int) -> dict:
    """Actions and gates live in the catalog registry (Task A3's predecessor
    surface), not the agents/loops registries — see catalog_repository.py.
    Stack-specific gate variants (check_python/check_dotnet, per
    seed_blueprints.py) are not substituted here: deferred, see task report."""
    node = await conn.fetchrow("SELECT id, version FROM catalog_nodes WHERE name = $1", name)
    if node is None:
        raise RefNotFound(f"{name}@{version}")
    if node["version"] == version:
        current = await conn.fetchrow("SELECT * FROM catalog_nodes WHERE id = $1", node["id"])
        return {"config": _curate_config(dict(current))}
    return await _catalog_snapshot(conn, node["id"], name, version)


async def _catalog_snapshot(conn, node_id, name: str, version: int) -> dict:
    snapshot = await conn.fetchrow(
        "SELECT config_snapshot FROM catalog_node_versions WHERE catalog_node_id = $1 AND version = $2",
        node_id, version,
    )
    if snapshot is None:
        raise RefNotFound(f"{name}@{version}")
    return {"config": _curate_config(json.loads(snapshot["config_snapshot"]))}


def _curate_config(row: dict) -> dict:
    """Strip row facts before a leaf's config enters the hashed closure — see
    _NON_CONTENT_KEYS. Applied at every fetch path that builds `config`, not
    just the one a reviewer happened to look at first.

    Also JSON-decodes every JSONB column asyncpg handed back as a raw string
    (no codec is registered on this pool — the same fact `_fetch_loop_version`
    already works around for the `graph` column). Left undecoded, PinCompiler
    reads `config.defaults.system_prompt` / `config.model_binding.model` as
    JsonElement objects; a raw string there means every such lookup misses
    silently and an agent node compiles with no prompt, no model, and no
    error — the "pin that looks resolved and is not" the spec's testing
    section names as this slice's predictable defect.
    """
    return {k: _maybe_json_decode(v) for k, v in row.items() if k not in _NON_CONTENT_KEYS}


def _maybe_json_decode(value):
    if not isinstance(value, str):
        return value
    try:
        decoded = json.loads(value)
    except ValueError:
        return value
    return decoded if isinstance(decoded, (dict, list)) else value
