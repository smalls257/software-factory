#!/usr/bin/env python3
"""SF-SUBSTRATE-R001 — runtime-substrate freeze, enforced on the diff.

Violation prevented: Distributed Monolith (rewrite-by-accretion). See the header
of scripts/gates/substrate_paths.txt for why the gate is on the DIFF LOCATION
rather than on the code's content.

Two failure directions are checked, because a freeze can fail in both:

  RED-FROM-BIRTH   a PR touches a frozen path without the acknowledgment label.
                   The label IS the designed path; the message says so, so the
                   gate's first three uses read as intended behavior rather than
                   as something to disable.

  GREEN-BECAUSE-VACUOUS  the manifest lists paths that no longer exist, so it
                   guards nothing and nobody notices. Checked by --verify-manifest
                   on every run, not only when the diff is non-empty.

Usage:
  python scripts/gates/check_substrate_diff.py --base origin/main [--label-present]
  python scripts/gates/check_substrate_diff.py --verify-manifest
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

MANIFEST = "scripts/gates/substrate_paths.txt"


def _repo_root(explicit: str | None) -> Path:
    # SF-GUARD-R001: never cwd.
    if explicit:
        return Path(explicit).resolve()
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=True,
                         cwd=Path(__file__).resolve().parent).stdout.strip()
    return Path(out)


def load_manifest(root: Path) -> list[str]:
    path = root / MANIFEST
    if not path.exists():
        sys.exit(f"missing {MANIFEST} — the freeze would pass vacuously")
    entries = [ln.strip() for ln in path.read_text().splitlines()
               if ln.strip() and not ln.lstrip().startswith("#")]
    if not entries:
        sys.exit(f"{MANIFEST} declares no paths — a freeze that freezes nothing")
    return entries


def verify_manifest(root: Path, entries: list[str]) -> int:
    missing = [e for e in entries if not (root / e).exists()]
    if missing:
        print("SF-SUBSTRATE-R001: freeze manifest points at paths that do not exist.\n"
              "The freeze silently stopped covering them — this is the green-because-\n"
              "vacuous failure, which goes unnoticed far longer than a red gate.\n",
              file=sys.stderr)
        for entry in missing:
            print(f"  MISSING  {entry}", file=sys.stderr)
        print(f"\nFix {MANIFEST}: update the path if it moved, or delete the line if the\n"
              "substrate it named is genuinely gone (and say which in the PR).",
              file=sys.stderr)
        return 1
    print(f"SF-SUBSTRATE-R001: manifest OK — all {len(entries)} frozen paths resolve.")
    return 0


def changed_files(root: Path, base: str) -> list[str]:
    """Files this branch changed relative to the merge base with `base`."""
    merge_base = subprocess.run(["git", "merge-base", base, "HEAD"],
                                cwd=root, capture_output=True, text=True)
    if merge_base.returncode != 0:
        # Fail loudly. A missing merge base (shallow clone) would otherwise make
        # the diff empty and the gate pass — a Silent Fallback inside the gate.
        sys.exit(
            f"SF-SUBSTRATE-R001: cannot compute merge-base with {base!r}: "
            f"{merge_base.stderr.strip()}\nUse actions/checkout with fetch-depth: 0. "
            f"An empty diff from a shallow clone would pass this gate for the wrong reason."
        )
    diff = subprocess.run(["git", "diff", "--name-only", f"{merge_base.stdout.strip()}...HEAD"],
                          cwd=root, capture_output=True, text=True, check=True)
    return [ln for ln in diff.stdout.splitlines() if ln.strip()]


def touched(entries: list[str], files: list[str]) -> list[tuple[str, str]]:
    """Match changed files against frozen entries, anchored at the path start.

    Anchoring matters: an unanchored substring match would let `factory/docker/`
    match `vendor/factory/docker/`, and would miss nothing it should catch.
    """
    hits = []
    for path in files:
        for entry in entries:
            if entry.endswith("/") and path.startswith(entry):
                hits.append((path, entry))
                break
            if path == entry:
                hits.append((path, entry))
                break
    return hits


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None)
    parser.add_argument("--base", default=None, help="base ref, e.g. origin/main")
    parser.add_argument("--label-present", action="store_true",
                        help="the PR carries the `substrate-change` label")
    parser.add_argument("--verify-manifest", action="store_true",
                        help="only check that every frozen path still exists")
    args = parser.parse_args()

    root = _repo_root(args.root)
    entries = load_manifest(root)

    # Always run, even on a label-carrying PR: a stale manifest is a silent hole.
    status = verify_manifest(root, entries)
    if status or args.verify_manifest:
        return status

    if not args.base:
        print("SF-SUBSTRATE-R001: no --base given; manifest verified, diff not checked.")
        return 0

    hits = touched(entries, changed_files(root, args.base))
    if not hits:
        print("SF-SUBSTRATE-R001: OK — no frozen substrate path touched.")
        return 0

    if args.label_present:
        print("SF-SUBSTRATE-R001: substrate touched WITH the `substrate-change` label — allowed.")
        for path, entry in hits:
            print(f"  {path}  (frozen by: {entry})")
        print("\nEnumerate these in the phase close-out with the reason each was needed.\n"
              "The freeze's whole purpose is that this list stays short and explained.")
        return 0

    print("SF-SUBSTRATE-R001: this PR edits the FROZEN runtime substrate.\n", file=sys.stderr)
    for path, entry in hits:
        print(f"  {path}\n      frozen by manifest entry: {entry}", file=sys.stderr)
    print(
        "\nWHY THIS EXISTS: the plan's hard rule is that a composition change which\n"
        "requires substrate edits has proven the layers inseparable — which turns this\n"
        "into the full rewrite that was explicitly rejected. Temporal, the sandbox,\n"
        "auth, migrations and the worker hold years of accumulated production fixes.\n"
        "\nTHIS IS NOT A GATE TO DISABLE. The label is the designed path:\n"
        "  1. If the substrate edit is genuinely required, add the `substrate-change`\n"
        "     label to the PR and state in the description WHY the composition work\n"
        "     could not be done without it.\n"
        "  2. If it is not required, move the change into the composition layer.\n"
        "\nPhase 0 fixes are EXPECTED to need the label (the egress fix touches\n"
        "temporal_activities/, the boot fix touches migrations/). A labelled PR is the\n"
        "gate working, not the gate being bypassed.\n",
        file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
