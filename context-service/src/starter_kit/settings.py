"""Whether the platform must have a starter kit, and where it lives.

An unset mode means `required`: an absent kit is a deployment fault, so the
default must make it loud. Running without a kit is an explicit choice."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_KIT_DIR = "/opt/starter-kit"
KIT_MODES = ("required", "disabled")


class StarterKitMissing(RuntimeError):
    """The kit is required but its mount is absent or empty."""


@dataclass(frozen=True)
class KitSettings:
    mode: str
    directory: Path


def load_kit_settings(env: Mapping[str, str]) -> KitSettings:
    mode = env.get("FACTORY_STARTER_KIT") or "required"
    if mode not in KIT_MODES:
        raise ValueError(f"FACTORY_STARTER_KIT must be 'required' or 'disabled', got {mode!r}")
    return KitSettings(mode=mode, directory=Path(env.get("FACTORY_STARTER_KIT_DIR") or DEFAULT_KIT_DIR))
