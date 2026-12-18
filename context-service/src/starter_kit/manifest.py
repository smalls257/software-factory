"""Reading `kit.json` and checking the kit's action needs against the platform.

The kit and the platform ship from one repo but are built and mounted separately,
so the manifest is the only place the kit can say which action versions its loops call."""

from __future__ import annotations

import json
from pathlib import Path

from .settings import StarterKitMissing

REQUIRED_KEYS = ("name", "version", "requires_actions")


def read_kit_manifest(directory: Path) -> dict:
    path = directory / "kit.json"
    if not path.is_file():
        raise StarterKitMissing(
            f"starter kit not found at {directory}. Check that starter-kit/ is mounted there, "
            "or set FACTORY_STARTER_KIT=disabled to run without it."
        )
    manifest = json.loads(path.read_text(encoding="utf-8"))
    missing = [key for key in REQUIRED_KEYS if key not in manifest]
    if missing:
        raise ValueError(f"{path} is missing required keys: {', '.join(missing)}")
    return manifest


def missing_required_actions(manifest: dict, declared: dict[str, int]) -> list[str]:
    """One line per action the platform lacks or declares at a lower version."""
    return [
        f"{name}@{needed} (platform has {declared.get(name, 'none')})"
        for name, needed in sorted(manifest["requires_actions"].items())
        if declared.get(name, 0) < needed
    ]
