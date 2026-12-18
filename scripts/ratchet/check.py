#!/usr/bin/env python3
"""SF-MODEL-R003 — Convergence ratchet: legacy coupling must remain 0.

Violation prevented: Paper Tiger. After Phase 3 / scorched-earth deletion of
legacy composition modules, all legacy coupling counts must remain zero and
scripts/ratchet/legacy_baseline.json must remain deleted.

Usage:
    python scripts/ratchet/check.py [--root <repo-root>]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

BASELINE_NAME = "legacy_baseline.json"

# Directories that are copies of the tree, not the tree. Counting them would
# multiply every metric by the number of worktrees a developer happens to have.
EXCLUDED_DIR_PARTS = {".worktrees", "worktrees", ".git", "node_modules",
                      ".venv", "venv", "__pycache__", ".next"}


# ── metric definitions ────────────────────────────────────────────────────────
# Each metric declares WHAT it globs and WHAT it matches; ceiling is 0.

METRICS: dict[str, dict] = {
    "modules_importing_blueprints_common": {
        "roots": ["factory"],
        "suffixes": [".py"],
        "patterns": [r"from factory\.blueprints\._common import",
                     r"from \._common import",
                     r"blueprints\._common"],
        "unit": "files",
        "why": "Modules coupled to the deleted legacy composition module factory/blueprints/_common.",
    },
    "frozen_mechanism_callers": {
        "roots": ["factory"],
        "suffixes": [".py"],
        "patterns": [r"@lifecycle\(", r"@loop_template\(", r"@project_loop\(",
                     r"from factory\.internal_sdk\.lifecycle import",
                     r"from factory\.internal_sdk\.loop_template import",
                     r"from factory\.internal_sdk\.project_loop import"],
        "unit": "matches",
        "why": "Call sites of the retired authoring decorators (@lifecycle / @loop_template / @project_loop).",
    },
}


def _iter_files(root: Path, spec: dict) -> list[Path]:
    """Resolve a metric's declared roots to concrete files, skipping tree copies."""
    found: list[Path] = []
    for entry in spec["roots"]:
        target = root / entry
        if target.is_file():
            found.append(target)
            continue
        if not target.is_dir():
            continue
        for path in target.rglob("*"):
            if not path.is_file() or path.suffix not in spec["suffixes"]:
                continue
            if EXCLUDED_DIR_PARTS & set(path.relative_to(root).parts):
                continue
            found.append(path)
    return found


def measure(root: Path) -> dict[str, int]:
    """Count every legacy coupling metric across declared roots."""
    compiled = {n: [re.compile(p, re.MULTILINE) for p in s["patterns"]]
                for n, s in METRICS.items()}
    counts: dict[str, int] = {}
    for name, spec in METRICS.items():
        total = 0
        for path in _iter_files(root, spec):
            text = path.read_text(errors="ignore")
            hits = sum(len(rx.findall(text)) for rx in compiled[name])
            total += (1 if hits else 0) if spec["unit"] == "files" else hits
        counts[name] = total
    return counts


def _report(name: str, actual: int) -> str:
    return (f"  {name}: {actual} > 0\n"
            f"      why it is counted: {METRICS[name]['why']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None,
                        help="repo root; defaults to the git toplevel, NEVER cwd")
    args = parser.parse_args()

    # SF-GUARD-R001: never cwd. A checker defaulting to the current directory
    # reports success when run from an empty one — a guard that cannot fail.
    if args.root:
        root = Path(args.root).resolve()
    else:
        root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"],
                                   capture_output=True, text=True, check=True,
                                   cwd=Path(__file__).resolve().parent).stdout.strip())

    retired_baseline = Path(__file__).resolve().parent / BASELINE_NAME
    if retired_baseline.exists():
        print(f"SF-MODEL-R003: {retired_baseline} must remain deleted (Phase 3 exit).",
              file=sys.stderr)
        return 1

    for name, spec in METRICS.items():
        if not _iter_files(root, spec):
            print(f"SF-MODEL-R003: metric {name!r} matched ZERO files under {root} — "
                  f"its roots are stale, so the count of 0 is meaningless.", file=sys.stderr)
            return 2

    actual = measure(root)
    regressions = [_report(n, actual[n]) for n in METRICS if actual[n] > 0]
    if regressions:
        print("SF-MODEL-R003: legacy coupling detected (ceiling is 0).\n")
        print("\n".join(regressions))
        return 1

    print("SF-MODEL-R003: OK — all legacy coupling metrics == 0.")
    for name in METRICS:
        print(f"  {name}: {actual[name]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
