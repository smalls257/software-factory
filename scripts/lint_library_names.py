#!/usr/bin/env python3
"""Reject bad names, missing titles and weak descriptions in actions and kit items.

Exits 1 on any problem, and also when it found nothing to lint: a linter that
passes on an empty folder would stay green after the folder was moved.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "sdk" / "src"))

from factory_sdk import naming  # noqa: E402

DEFAULT_ACTIONS = REPO_ROOT / "context-service" / "src" / "seed_data" / "actions"
RETIRED_FILE = REPO_ROOT / "scripts" / "gates" / "retired_names.txt"


@dataclass
class LibraryItem:
    kind: str
    name: str
    title: str | None = None
    description: str | None = None
    writes: list[str] | None = None
    checks_title: bool = True
    checks_description: bool = True
    source: str = field(default="", repr=False)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    retired = naming.parse_retired_names(RETIRED_FILE.read_text(encoding="utf-8"))
    actions, kit_items = list(_json_items(args.actions, "*.json", "action")), list(_kit_items(args.kit))
    # Checked apart: real manifests must not hide a mistyped or emptied kit folder.
    if not actions or (args.kit is not None and not kit_items):
        print(f"nothing to lint in {args.actions if not actions else args.kit}", file=sys.stderr)
        return 1
    items = [*actions, *kit_items]
    problems = [p for item in items for p in lint_item(item, retired)]
    for problem in problems:
        print(f"{problem.rule} {problem.kind} {problem.name}: {problem.message}")
    return 1 if problems else 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actions", type=Path, default=DEFAULT_ACTIONS)
    parser.add_argument("--kit", type=Path, default=None)
    return parser.parse_args(argv)


def lint_item(item: LibraryItem, retired: set[tuple[str, str]]) -> list[naming.NamingProblem]:
    problems = [*naming.check_name(item.kind, item.name), *naming.check_not_retired(item.kind, item.name, retired)]
    if item.checks_title:
        problems += naming.check_title(item.kind, item.name, item.title)
    if item.checks_description:
        problems += naming.check_description(item.kind, item.name, item.description)
    if item.writes is not None:
        problems += naming.check_check_prefix(item.name, item.writes)
    return problems


def _kit_items(kit_dir: Path | None) -> Iterator[LibraryItem]:
    if kit_dir is None:
        return
    yield from _json_items(kit_dir / "agents", "*.json", "agent")
    yield from _json_items(kit_dir / "loops", "*.json", "loop")
    yield from _skill_items(kit_dir / "skills")
    yield from _prompt_items(kit_dir / "prompts")


def _json_items(directory: Path, pattern: str, kind: str) -> Iterator[LibraryItem]:
    for path in sorted(directory.glob(pattern)):
        data = json.loads(path.read_text(encoding="utf-8"))
        yield LibraryItem(
            kind=kind,
            name=data.get("name", path.stem),
            title=data.get("title"),
            description=data.get("description"),
            writes=data.get("writes") if kind == "action" else None,
            source=str(path),
        )


def _skill_items(directory: Path) -> Iterator[LibraryItem]:
    for path in sorted(directory.glob("*/SKILL.md")):
        meta = _read_frontmatter(path)
        yield LibraryItem("skill", meta.get("name", path.parent.name), None, meta.get("description"),
                          checks_title=False, source=str(path))


def _prompt_items(directory: Path) -> Iterator[LibraryItem]:
    for path in sorted(directory.glob("*.md")):
        yield LibraryItem("prompt", path.stem, checks_title=False, checks_description=False, source=str(path))


def _read_frontmatter(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip().strip("\"'")
    return meta


if __name__ == "__main__":
    sys.exit(main())
