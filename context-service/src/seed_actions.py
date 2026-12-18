"""Seed action manifests into the catalog at the versions they declare.

The manifests are generated from the action modules (factory/action_descriptor.py);
this module only reads and publishes them. It must not import `factory`, which is
absent from the context-service image.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from .implementations.declared_action_store import publish_declared_action

logger = logging.getLogger(__name__)

ACTION_MANIFEST_DIR = Path(__file__).resolve().parent / "seed_data" / "actions"
_UNHASHED_KEYS = frozenset({"content_hash", "history"})


def load_action_manifests(directory: Path = ACTION_MANIFEST_DIR) -> list[dict]:
    paths = sorted(directory.glob("*.json")) if directory.is_dir() else []
    if not paths:
        raise ValueError(f"no action manifests in {directory}")
    manifests = [_read_verified_manifest(path) for path in paths]
    return sorted(manifests, key=lambda manifest: manifest["name"])


async def seed_declared_actions(pool, manifests: list[dict]) -> dict[str, str]:
    outcomes: dict[str, str] = {}
    for manifest in manifests:
        outcomes[manifest["name"]] = await publish_declared_action(pool, manifest)
        logger.info(
            "Action '%s' v%s: %s", manifest["name"], manifest["version"], outcomes[manifest["name"]]
        )
    return outcomes


def declared_versions(manifests: list[dict]) -> dict[str, int]:
    return {manifest["name"]: manifest["version"] for manifest in manifests}


def _read_verified_manifest(path: Path) -> dict:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if _recompute_hash(manifest) != manifest.get("content_hash"):
        raise ValueError(f"{path.name}: content_hash does not match the manifest fields")
    return manifest


def _recompute_hash(manifest: dict) -> str:
    hashed = {key: value for key, value in manifest.items() if key not in _UNHASHED_KEYS}
    canonical = json.dumps(hashed, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
