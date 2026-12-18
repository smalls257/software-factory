#!/usr/bin/env python3
"""SF-EXPIRY-R001 — every exception artifact carries a machine-checked expiry.

Violation prevented: Fossil Comments, in enforcement form. "TODO: remove after
v2" dated 2019, rendered as CI config. Grandfather lists, ratchet baselines and
warn-only tiers all decay into permanent policy unless something reads their
dates — and nothing else in this catalog reads a date. This is the only
mechanism that stops "warn-only" from becoming "forever", which is the PH8
lesson generalized.

That name also dictates WHERE it looks. It enumerates a DIRECTORY
(scripts/ratchet/ and scripts/gates/) rather than matching a glob like
`.semgrep/**/*manifest*`: a fossil hides in the file your glob forgot, so the
rule is "every exception artifact lives in one enumerable place", enforced here.

ACCEPTED AND STATED TRADE-OFF: an expiry turns UNRELATED PRs red on the expiry
date. That is the design — deadlines must die loudly. It is also exactly how a
gate earns a bypass culture if the failure is mysterious. So every failure
message below names the stale entry, its owner, and the one-line renewal path.
Renewal requires editing the date AND the reason in a reviewed PR, which leaves
an Anchor behind explaining why the exception outlived its estimate.

Usage: python scripts/gates/check_expiries.py [--root <repo-root>] [--warn-days N]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

# The two directories that are allowed to hold exception artifacts. Anything
# granting an exemption MUST live here or this checker cannot see it.
EXCEPTION_DIRS = ("scripts/ratchet", "scripts/gates")

REQUIRED_FIELDS = ("expires", "owner", "reason")


class Entry:
    """One dated exception, wherever it was declared."""

    def __init__(self, source: Path, name: str, expires: str, owner: str, reason: str):
        self.source, self.name = source, name
        self.owner, self.reason = owner, reason
        try:
            self.expires = datetime.strptime(expires, "%Y-%m-%d").date()
        except ValueError:
            raise SystemExit(
                f"{source}: entry {name!r} has expires={expires!r}, which is not an "
                f"ISO date (YYYY-MM-DD). An unparseable date is an unbounded exception."
            )


def _harvest_json(path: Path) -> list[Entry]:
    """Pull dated entries out of a baseline JSON (the ratchet's shape)."""
    payload = json.loads(path.read_text())
    entries: list[Entry] = []
    for name, body in payload.get("metrics", {}).items():
        missing = [f for f in REQUIRED_FIELDS if not body.get(f)]
        if missing:
            raise SystemExit(
                f"{path}: entry {name!r} is missing {missing}. An exception without an "
                f"owner and a death date is a Fossil that executes — add both."
            )
        entries.append(Entry(path, name, body["expires"], body["owner"], body["reason"]))
    return entries


def _harvest_manifest(path: Path) -> list[Entry]:
    """Pull dated entries out of a `# expires: / # owner: / # reason:` header.

    Used by the plain-text allowlists (substrate paths, seam files) so a text
    artifact is governed by the same clock as a JSON one.
    """
    header: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if not line.startswith("#"):
            continue
        stripped = line.lstrip("# ").strip()
        for field in REQUIRED_FIELDS:
            if stripped.lower().startswith(f"{field}:"):
                header[field] = stripped.split(":", 1)[1].strip()
    if "expires" not in header:
        return []
    missing = [f for f in REQUIRED_FIELDS if f not in header]
    if missing:
        raise SystemExit(
            f"{path}: declares an expiry but is missing {missing}. Add "
            f"`# owner:` and `# reason:` lines — an anonymous deadline is nobody's."
        )
    return [Entry(path, path.name, header["expires"], header["owner"], header["reason"])]


def harvest(root: Path) -> list[Entry]:
    entries: list[Entry] = []
    scanned = 0
    self_path = Path(__file__).resolve()
    for rel in EXCEPTION_DIRS:
        directory = root / rel
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*")):
            # SF-GUARD-R001: a tree-scanning guard excludes its own source, or it
            # matches the very strings it exists to look for.
            if not path.is_file() or path.resolve() == self_path:
                continue
            if path.suffix == ".json":
                entries.extend(_harvest_json(path))
                scanned += 1
            elif path.suffix in (".txt", ".cfg"):
                entries.extend(_harvest_manifest(path))
                scanned += 1
    if scanned == 0:
        raise SystemExit(
            f"SF-EXPIRY-R001: scanned ZERO exception artifacts under {root}. Either "
            f"--root is wrong or {EXCEPTION_DIRS} moved. A checker that reads nothing "
            f"passes vacuously, which is worse than failing."
        )
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None,
                        help="repo root; defaults to the git toplevel, NEVER cwd")
    parser.add_argument("--warn-days", type=int, default=30,
                        help="print a heads-up this many days before an expiry")
    args = parser.parse_args()

    if args.root:
        root = Path(args.root).resolve()
    else:
        root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"],
                                   capture_output=True, text=True, check=True,
                                   cwd=Path(__file__).resolve().parent).stdout.strip())

    entries = harvest(root)
    today = date.today()
    stale = [e for e in entries if e.expires < today]
    soon = [e for e in entries if today <= e.expires <= today + timedelta(days=args.warn_days)]

    for entry in soon:
        print(f"SF-EXPIRY-R001 (heads-up): {entry.name} in "
              f"{entry.source.relative_to(root)} expires {entry.expires} "
              f"— owner: {entry.owner}")

    if stale:
        print("\nSF-EXPIRY-R001: an exception outlived its death date.\n", file=sys.stderr)
        for entry in stale:
            print(
                f"  STALE  {entry.name}\n"
                f"    declared in : {entry.source.relative_to(root)}\n"
                f"    expired     : {entry.expires} ({(today - entry.expires).days} days ago)\n"
                f"    owner       : {entry.owner}\n"
                f"    reason given: {entry.reason}\n"
                f"    TO FIX (one of, in preference order):\n"
                f"      1. Do the work and DELETE the entry — that is what the date was for.\n"
                f"      2. Renew it: edit `expires` AND `reason` in the same PR, saying what\n"
                f"         changed. A renewal without a new reason is how 'temporary' dies.\n",
                file=sys.stderr,
            )
        print("This PR is red because of a deadline, not because of your change. That is "
              "deliberate: expiries that only fire on the owner's PRs never fire.",
              file=sys.stderr)
        return 1

    print(f"SF-EXPIRY-R001: OK — {len(entries)} dated exception(s), none past due.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
