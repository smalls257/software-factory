"""kit.json requires_actions: the action versions the platform must declare for the kit's loops."""
from __future__ import annotations

import json
from pathlib import Path

from .loops import action_refs


def required_actions(loop_jsons: list[dict]) -> dict[str, int]:
    required: dict[str, int] = {}
    for loop_json in loop_jsons:
        for name, version in action_refs(loop_json).items():
            if required.setdefault(name, version) != version:
                raise ValueError(f"loops need different versions of action {name}: {required[name]} and {version}")
    return dict(sorted(required.items()))


def manifest_bytes(kit_dir: Path, requires_actions: dict[str, int]) -> bytes:
    manifest = json.loads((kit_dir / "kit.json").read_text(encoding="utf-8"))
    manifest["requires_actions"] = requires_actions
    return (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
