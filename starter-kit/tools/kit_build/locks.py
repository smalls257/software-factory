"""Version locks: the platform upserts on (namespace, name, version) and overwrites
what is there, so an edit without a version bump would silently rewrite a published
version under every loop that pinned it. A lock records each version's content hash
so that edit fails the build instead."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

LOCKED_KINDS = {"agent": "agents", "loop": "loops"}


def serialize(payload: dict) -> bytes:
    """Stable bytes, so the lock hash only moves when the content moves."""
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")


def content_hash(built_bytes: bytes) -> str:
    return hashlib.sha256(built_bytes).hexdigest()


def lock_path(kit_dir: Path, kind: str, name: str) -> Path:
    return kit_dir / ".locks" / kind / f"{name}.json"


def read_lock(kit_dir: Path, kind: str, name: str) -> dict[str, str]:
    path = lock_path(kit_dir, kind, name)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def lock_problem(kit_dir: Path, kind: str, name: str, version: int, built_bytes: bytes) -> str | None:
    """Why this built content cannot be locked at this version, or None when it can."""
    recorded = read_lock(kit_dir, kind, name).get(str(version))
    if recorded is None:
        return f"{kind} {name}@{version}: no lock recorded"
    if recorded != content_hash(built_bytes):
        return f"{kind} {name}@{version}: changed without a version bump"
    return None


def record_lock(kit_dir: Path, kind: str, name: str, version: int, built_bytes: bytes) -> None:
    """Add this version's hash. Older versions stay, so history is never rewritten."""
    entries = read_lock(kit_dir, kind, name)
    problem = lock_problem(kit_dir, kind, name, version, built_bytes)
    if problem and entries.get(str(version)) is not None:
        raise ValueError(problem)
    entries[str(version)] = content_hash(built_bytes)
    path = lock_path(kit_dir, kind, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(serialize(entries))


def check_locks(kit_dir: Path) -> list[str]:
    """One problem per built file whose bytes do not match its lock."""
    problems: list[str] = []
    for kind, folder in LOCKED_KINDS.items():
        for built in sorted((kit_dir / folder).glob("*.json")):
            version = json.loads(built.read_text(encoding="utf-8"))["version"]
            problem = lock_problem(kit_dir, kind, built.stem, version, built.read_bytes())
            if problem:
                problems.append(problem)
    return problems
