"""Pure shaping of a Loop publish payload, shared by every publish path."""


def normalize_loop_payload(payload: dict) -> dict:
    """Copy a top-level `execution_mode` (and declared `required_secrets`) into `graph`, returning a new dict.

    The runner reads the mode from the stored graph, so a publish path that
    skips this copy would silently run an observer loop as a sandbox loop.
    One shared function keeps the HTTP route and git sync from drifting.
    """
    normalized = dict(payload)
    graph = normalized.get("graph")
    if isinstance(graph, dict):
        normalized["graph"] = _with_graph_level_fields(graph, normalized)
    return normalized


def _with_graph_level_fields(graph: dict, payload: dict) -> dict:
    """Both live in `graph` because loop_versions has no column for them and a column would need a
    migration of the hashed content; the pin cut reads them back from there."""
    copied = {k: payload[k] for k in ("execution_mode", "required_secrets") if payload.get(k) and k not in graph}
    return {**graph, **copied}
