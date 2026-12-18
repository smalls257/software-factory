"""Read a skill or plugin directory into the `files` list the pin closure carries (C7).

Violation prevented: Paper Tiger. A skill stored as its instructions only is "attached" in the
UI while its scripts and references never reach the agent. A cap that truncated would be the
same failure one level down (Silent Fallback), so every limit here raises with the artifact named.
"""

from __future__ import annotations

from pathlib import Path

MAX_ARTIFACT_BYTES = 512 * 1024
_SKIPPED_DIRS = frozenset({".git"})


def read_artifact_files(root: Path, *, label: str) -> list[dict[str, str]]:
    """Return every text file under `root` as {"path", "content"}, or raise ValueError naming `label`."""
    entries = [_read_entry(root, path, label) for path in _artifact_paths(root)]
    total = sum(len(e["content"].encode("utf-8")) for e in entries)
    if total > MAX_ARTIFACT_BYTES:
        raise ValueError(f"{label} is {total} bytes of files; the limit is {MAX_ARTIFACT_BYTES // 1024} KB per artifact")
    return entries


def _artifact_paths(root: Path) -> list[Path]:
    kept = (p for p in root.rglob("*") if not _SKIPPED_DIRS.intersection(p.relative_to(root).parts))
    return sorted(p for p in kept if p.is_symlink() or p.is_file())


def _read_entry(root: Path, path: Path, label: str) -> dict[str, str]:
    rel = path.relative_to(root).as_posix()
    if path.is_symlink():
        raise ValueError(f"{label} contains a symlink ({rel}); symlinks could read outside the repository")
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} contains a non-text file ({rel}); only text files are supported") from exc
    return {"path": rel, "content": content}
