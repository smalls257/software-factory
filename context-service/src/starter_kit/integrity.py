"""Edit-without-bump detection and name checks for the kit's built files.

The registries overwrite a version in place, so a changed file under an
unchanged version would silently rewrite what published loops pin. The kit's
build tool records a hash per version in `.locks/`; this module re-checks it.
Agents and loops must have a lock. Skills and prompts are checked only when a
lock exists, because the build tool does not write those yet."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..git_sync_parsers import parse_frontmatter

LOCK_REQUIRED_KINDS = ("agent", "loop")
HASHED_PATTERNS = ("agents/*.json", "loops/*.json", "skills/*/SKILL.md", "prompts/**/*.md")


def lock_problem_index(directory: Path) -> dict[tuple[str, str], str]:
    """Problem text keyed by (kind, file-derived item name), so callers can skip exactly those items."""
    index: dict[tuple[str, str], str] = {}
    for kind, name, path in built_files(directory):
        if problem := _lock_problem(directory, kind, name, path):
            index[(kind, name)] = problem
    return index


def verify_kit_locks(directory: Path) -> list[str]:
    return list(lock_problem_index(directory).values())


def kit_content_hash(directory: Path) -> str:
    """sha256 over the sorted (relative path, file hash) pairs of the synced files."""
    files = sorted({p for pattern in HASHED_PATTERNS for p in directory.glob(pattern) if p.is_file()})
    digest = hashlib.sha256()
    for path in files:
        digest.update(f"{path.relative_to(directory).as_posix()}:{_file_hash(path)}\n".encode())
    return digest.hexdigest()


def built_files(directory: Path) -> list[tuple[str, str, Path]]:
    """(kind, name derived from the file's location, path) for every synced file."""
    found = [("agent", p.stem, p) for p in sorted((directory / "agents").glob("*.json"))]
    found += [("loop", p.stem, p) for p in sorted((directory / "loops").glob("*.json"))]
    found += [("skill", p.parent.name, p) for p in sorted((directory / "skills").glob("*/SKILL.md"))]
    prompts = directory / "prompts"
    found += [("prompt", p.relative_to(prompts).with_suffix("").as_posix(), p) for p in sorted(prompts.glob("**/*.md"))]
    return found


def name_mismatch_problems(kind: str, items: list) -> dict[tuple[str, str], str]:
    """Items whose declared name differs from their file's, which would dodge lock checks keyed on the file."""
    problems: dict[tuple[str, str], str] = {}
    for item in items:
        file_name = _file_name_of(kind, _source_path(item))
        if file_name != item.name:
            problems[(kind, item.name)] = f"{kind} file {file_name!r} declares name {item.name!r}; skipped"
    return problems


def _source_path(item) -> str:
    return item.derived_from["git_source_path"] if hasattr(item, "derived_from") else item.source_path


def _file_name_of(kind: str, source_path: str) -> str:
    path = Path(source_path)
    if kind == "skill":
        return path.parent.name
    if kind == "prompt":
        return path.relative_to("prompts").with_suffix("").as_posix()
    return path.stem


def _lock_problem(directory: Path, kind: str, name: str, built: Path) -> str | None:
    lock = directory / ".locks" / kind / f"{name}.json"
    if not lock.is_file():
        return f"{kind} {name}: no lock recorded" if kind in LOCK_REQUIRED_KINDS else None
    try:
        recorded = json.loads(lock.read_text(encoding="utf-8"))
        version = _item_version(kind, built)
    except (ValueError, KeyError, OSError) as exc:
        return f"{kind} {name}: unreadable lock or file ({exc})"
    label = f"{kind} {name}@{version}"
    if str(version) not in recorded:
        return f"{label}: no lock recorded"
    return None if recorded[str(version)] == _file_hash(built) else f"{label} changed without a version bump"


def _item_version(kind: str, built: Path):
    if built.suffix == ".json":
        return json.loads(built.read_text(encoding="utf-8"))["version"]
    meta, _ = parse_frontmatter(built.read_text(encoding="utf-8"), built.name)
    return int(meta.get("version", 1))


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
