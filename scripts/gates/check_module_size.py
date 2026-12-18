#!/usr/bin/env python3
"""Module-size gate: new modules over 200 lines block, grown old ones only warn.

Violation prevented: God Class / God Method at module scale. CLAUDE.md calls
modules over 200 lines a warning sign, but a warning nobody reads never stops a
file from growing. Blocking only NEW files draws the line where it is free to
hold it: an author splits a module before it exists. Existing oversized files
are legacy; failing every unrelated edit to them would train people to route
around the hook, so they get a loud warning on stderr and a zero exit.

Usage: check_module_size.py [--root <repo-root>] [--max-lines N]
           [--new-files <paths...>] [--modified-files <paths...>]
Paths are relative to --root (default: the git top-level, never the cwd).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

DEFAULT_MAX_LINES = 200
SOURCE_SUFFIXES = (".py", ".cs", ".ts", ".tsx")
TEST_SUFFIXES = (".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")
# Tests, characterization pins, e2e suites and generated migrations are long by
# nature; a size cap on them would only encourage splitting fixtures apart.
EXEMPT_DIRS = frozenset({
    "tests", "characterization", "e2e", "migrations", "__tests__", "node_modules", "dist", "coverage",
})
EXEMPT_FILE_NAMES = frozenset({"Migrations.cs"})
OWN_SOURCE = Path(__file__).resolve()


def is_size_checked(root: Path, relative_path: str) -> bool:
    path = root / relative_path
    lower_name = path.name.lower()
    if path.suffix not in SOURCE_SUFFIXES or lower_name in EXEMPT_FILE_NAMES or lower_name == "migrations.cs":
        return False
    if any(lower_name.endswith(sfx) for sfx in TEST_SUFFIXES):
        return False
    if path.resolve() == OWN_SOURCE or not path.is_file():
        return False
    directories = {part.lower() for part in Path(relative_path).parts[:-1]}
    return not directories & EXEMPT_DIRS


def count_lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8", errors="replace").splitlines())


def find_oversized(root: Path, relative_paths: list[str], max_lines: int) -> list[tuple[str, int]]:
    measured = [(p, count_lines(root / p)) for p in relative_paths if is_size_checked(root, p)]
    return [(path, lines) for path, lines in measured if lines > max_lines]


def report(oversized: list[tuple[str, int]], max_lines: int, label: str, advice: str) -> None:
    for path, lines in oversized:
        print(f"check_module_size: {label}: {path} has {lines} lines (max {max_lines}); {advice}", file=sys.stderr)


def run_gate(root: Path, new_files: list[str], modified_files: list[str], max_lines: int) -> int:
    too_big_new = find_oversized(root, new_files, max_lines)
    too_big_modified = find_oversized(root, modified_files, max_lines)
    report(too_big_new, max_lines, "ERROR", "split it into cohesive modules before adding it")
    report(too_big_modified, max_lines, "WARNING", "consider extracting a module on your next touch")
    return 1 if too_big_new else 0


def resolve_root(explicit_root: str | None) -> Path:
    if explicit_root:
        return Path(explicit_root).resolve()
    top_level = subprocess.check_output(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=OWN_SOURCE.parent,
        text=True,
    )
    return Path(top_level.strip())


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", help="repository root; defaults to the git top-level")
    parser.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    parser.add_argument("--new-files", nargs="*", default=[], help="newly added files; oversized ones fail")
    parser.add_argument("--modified-files", nargs="*", default=[], help="edited files; oversized ones warn")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = resolve_root(args.root)
    return run_gate(root, args.new_files, args.modified_files, args.max_lines)


if __name__ == "__main__":
    sys.exit(main())
