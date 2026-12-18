"""Loop sources (@loop DSL modules) to loop JSON, and the action references inside them."""
from __future__ import annotations

import re
from pathlib import Path

# `gate:` names an action too; it only adds that the run pauses there for a person.
ACTION_REF = re.compile(r"^(?:action|gate):([^@\s]+)@(\d+)$")


def build_loop(source_path: Path) -> dict:
    from factory_sdk.loader import _exec_user_module, load_loop
    from factory_sdk.result import Ok

    module = _exec_user_module(str(source_path), registry_name=f"_kit_loop_{source_path.stem}")
    for constant in ("VERSION", "TITLE"):
        if not hasattr(module, constant):
            raise ValueError(f"{source_path.name}: missing module constant {constant}")
    result = load_loop(str(source_path))
    if not isinstance(result, Ok):
        raise ValueError(result.error)
    return {**result.value, "version": module.VERSION, "title": module.TITLE}


def action_refs(loop_json: dict) -> dict[str, int]:
    """Action name -> version for every pinned action node anywhere in the loop graph."""
    refs: dict[str, int] = {}
    for text in _strings(loop_json.get("graph", {})):
        match = ACTION_REF.match(text)
        if match:
            refs[match.group(1)] = int(match.group(2))
    return refs


def _strings(value: object):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
