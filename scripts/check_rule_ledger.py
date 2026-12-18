#!/usr/bin/env python3
"""SF-LEDGER-R001 — declared rule IDs vs mechanical enforcers.

Violation prevented: Paper Tiger, at the meta level. This repo declares ~260
distinct rule IDs across its AGENTS.md files and backs them with ~57 semgrep
rules and a handful of architecture tests. Every unenforced ID reads to a
newcomer — human or agent — as a guarantee, and guards nothing.

The name dictates the SHAPE of the response. "Paper Tiger" means the gap between
claim and enforcement is the defect, so the gate is a PARITY COUNT that must not
rise. It explicitly rules out the heroic alternative — writing 200 more rules —
which would itself produce a noisy gate people suppress, converting a documented
gap into a hidden one.

Green on day one by construction: the baseline is whatever the gap is today, so
this lands blocking immediately. A warn tier here would underclaim what the
ratchet already guarantees and would delay the only thing the gate does — stop
NEW unenforced IDs from being minted.

Usage: python scripts/check_rule_ledger.py [--root <repo-root>] [--update]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

import yaml

# One regex, used by the harvester AND by its planted-violation test. If the two
# ever diverge, the test proves a rule the checker cannot see — which is the
# defect this repo already shipped once (a guard that grepped for a string it
# itself contained).
RULE_ID = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+-R[0-9]+[a-z]?\b")

BASELINE = "scripts/ratchet/rule_ledger_baseline.txt"

EXCLUDED_DIR_PARTS = {".worktrees", "worktrees", ".git", "node_modules",
                      ".venv", "venv", "__pycache__", ".next"}


def _repo_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=True,
                         cwd=Path(__file__).resolve().parent).stdout.strip()
    return Path(out)


def _relevant(root: Path, path: Path) -> bool:
    return not (EXCLUDED_DIR_PARTS & set(path.relative_to(root).parts))


def declared_ids(root: Path) -> set[str]:
    """Rule IDs claimed in prose, across every AGENTS.md."""
    found: set[str] = set()
    for path in root.rglob("AGENTS.md"):
        if _relevant(root, path):
            found.update(RULE_ID.findall(path.read_text(errors="ignore")))
    return found


def enforced_ids(root: Path) -> set[str]:
    """Rule IDs backed by something that actually executes.

    Harvested from semgrep rule `id:` FIELDS — never filenames, which can claim
    an ID the rules inside do not define — and from the C# architecture tests,
    whose doc-comments carry the ID they assert.
    """
    found: set[str] = set()

    for path in (root / ".semgrep").rglob("*.yaml"):
        try:
            document = yaml.safe_load(path.read_text())
        except yaml.YAMLError:
            continue
        for rule in (document or {}).get("rules", []):
            found.update(RULE_ID.findall(str(rule.get("id", ""))))

    for path in root.rglob("Architecture/*.cs"):
        if _relevant(root, path):
            found.update(RULE_ID.findall(path.read_text(errors="ignore")))

    # Python architecture/guard tests may assert an ID in a docstring too.
    for pattern in ("factory/tests/architecture/*.py", "scripts/tests/*.py"):
        for path in root.glob(pattern):
            found.update(RULE_ID.findall(path.read_text(errors="ignore")))

    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None,
                        help="repo root; defaults to the git toplevel, NEVER cwd")
    parser.add_argument("--update", action="store_true",
                        help="lower the baseline to today's gap (never raises)")
    args = parser.parse_args()

    root = _repo_root(args.root)
    declared = declared_ids(root)
    enforced = enforced_ids(root)

    if not declared:
        print(f"SF-LEDGER-R001: found ZERO declared rule IDs under {root}. Either "
              f"--root is wrong or the harvest regex broke — a gap of 0 measured "
              f"this way is meaningless, not good news.", file=sys.stderr)
        return 2

    unenforced = sorted(declared - enforced)
    baseline_path = root / BASELINE

    if args.update:
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            "# SF-LEDGER-R001 baseline — the count of DECLARED rule IDs with no\n"
            "# mechanical enforcer. Regenerate with:\n"
            "#     python scripts/check_rule_ledger.py --update\n"
            "# This number may only FALL. Every new prose rule must ship with an\n"
            "# enforcer, or the gap grows and this gate fails.\n"
            f"{len(unenforced)}\n"
        )
        print(f"SF-LEDGER-R001: baseline set to {len(unenforced)}")
        return 0

    if not baseline_path.exists():
        print(f"SF-LEDGER-R001: missing {BASELINE}. Seed it with --update.", file=sys.stderr)
        return 2

    baseline = int(next(
        line for line in baseline_path.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ))

    print(f"SF-LEDGER-R001: {len(declared)} declared, {len(enforced)} enforced, "
          f"{len(unenforced)} unenforced (baseline {baseline})")

    if len(unenforced) > baseline:
        added = len(unenforced) - baseline
        print(f"\nSF-LEDGER-R001: {added} NEW rule ID(s) declared with no enforcer.\n",
              file=sys.stderr)
        for rule_id in unenforced[-min(added * 3, 20):]:
            print(f"  unenforced: {rule_id}", file=sys.stderr)
        print(
            "\nAn AGENTS.md rule with no mechanical enforcer reads as a guarantee and\n"
            "guards nothing — the next reader (human or agent) will believe it.\n"
            "Either:\n"
            "  1. Add an enforcer — a semgrep rule whose `id:` field IS this ID, or an\n"
            "     Architecture test naming it in a doc-comment. (Preferred.)\n"
            "  2. If it genuinely cannot be mechanised, say so in the AGENTS.md line\n"
            "     itself and raise the baseline in the same PR, with the reason.\n"
            "Writing 200 more rules is NOT the fix: a noisy gate gets suppressed, which\n"
            "converts a documented gap into a hidden one.\n",
            file=sys.stderr)
        return 1

    if len(unenforced) < baseline:
        print(f"  {baseline - len(unenforced)} fewer than baseline — lower it with --update.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
