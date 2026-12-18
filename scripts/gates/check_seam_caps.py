#!/usr/bin/env python3
"""SF-SEAM-R002 — the shim and the seam stay too small to become permanent.

Violation prevented: God Method in larval form, growing inside the router. The
recurring strangler-fig post-mortem is "the temporary routing layer accumulated
logic until nobody dared delete it". Accumulation is the failure, so the gate is
on SIZE (CC 5 per function, 60 lines per file) rather than on any construct —
and the cap is stricter than the house CCN 15 because these files' whole job is
translation.

THIS CHECKER ARMS ITSELF. A cap whose file list is empty is vacuous, and a
vacuous gate is the failure direction that goes unnoticed longest. So:

  * every listed path must exist          (catches a moved/renamed seam)
  * if factory/composition/ exists but no seam is listed, that is a FAILURE
    (catches a seam born uncapped, which is the only moment the cap matters)

Usage: python scripts/gates/check_seam_caps.py [--root <repo-root>]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

MANIFEST = "scripts/gates/seam_files.txt"
MAX_CC = 5
MAX_LINES = 60

# When this package exists, a seam module exists too — and must be capped.
ARMING_TRIGGER = "factory/composition"


def _repo_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=True,
                         cwd=Path(__file__).resolve().parent).stdout.strip()
    return Path(out)


def _listed(root: Path) -> list[str]:
    path = root / MANIFEST
    if not path.exists():
        sys.exit(f"missing {MANIFEST} — the seam cap would pass vacuously")
    return [ln.strip() for ln in path.read_text().splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def _interpreters_with_lizard(root: Path) -> list[Path]:
    """Interpreters to try, in order: the one running this script (CI's system
    python, where the job pip-installs lizard), then the repo venv (local runs
    started by a bare `python3` that lacks it). Only existing paths are probed:
    Popen on a missing path raises, which is what crashed CI."""
    candidates = [Path(sys.executable), root / ".venv/bin/python"]
    return [c for c in candidates if c.is_file()]


def _has_lizard(interpreter: Path) -> bool:
    probe = subprocess.run([str(interpreter), "-c", "import lizard"], capture_output=True)
    return probe.returncode == 0


def _lizard(root: Path, files: list[str]) -> tuple[int, str]:
    interpreters = _interpreters_with_lizard(root)
    for interpreter in interpreters:
        if _has_lizard(interpreter):
            result = subprocess.run(
                [str(interpreter), "-m", "lizard", "-C", str(MAX_CC), "-w", *files],
                cwd=root, capture_output=True, text=True)
            return result.returncode, result.stdout + result.stderr
    tried = ", ".join(map(str, interpreters)) or "no interpreter found"
    sys.exit(f"SF-SEAM-R002: lizard is not importable (tried: {tried}) — "
             f"`pip install lizard` into the interpreter running this gate. "
             f"Refusing to pass without measuring.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None,
                        help="repo root; defaults to the git toplevel, NEVER cwd")
    args = parser.parse_args()
    root = _repo_root(args.root)
    listed = _listed(root)

    if not listed:
        if (root / ARMING_TRIGGER).exists():
            print(
                f"SF-SEAM-R002: {ARMING_TRIGGER}/ exists but {MANIFEST} lists no seam\n"
                f"module. The seam was born UNCAPPED — which is the one moment this gate\n"
                f"exists for, because a translation layer only becomes permanent by\n"
                f"accumulating logic before anyone thinks to measure it.\n\n"
                f"Add factory/composition/seam.py (and the Phase 1 alias shim) to\n"
                f"{MANIFEST} in the PR that creates them.\n", file=sys.stderr)
            return 1
        print(f"SF-SEAM-R002: not yet armed — no seam modules exist. This checker will "
              f"FAIL automatically the moment {ARMING_TRIGGER}/ appears without a listed "
              f"seam, so it cannot be forgotten.")
        return 0

    missing = [f for f in listed if not (root / f).exists()]
    if missing:
        print("SF-SEAM-R002: the seam manifest lists files that do not exist.\n"
              "The cap silently stopped covering them.\n", file=sys.stderr)
        for entry in missing:
            print(f"  MISSING  {entry}", file=sys.stderr)
        print(f"\nUpdate {MANIFEST}: repoint if the file moved, delete the line if the "
              f"seam is genuinely gone (say which in the PR).", file=sys.stderr)
        return 1

    failures: list[str] = []

    oversized = [f for f in listed
                 if len((root / f).read_text().splitlines()) > MAX_LINES]
    for entry in oversized:
        count = len((root / entry).read_text().splitlines())
        failures.append(f"  {entry}: {count} lines (cap {MAX_LINES})")

    status, output = _lizard(root, listed)
    if status != 0 or output.strip():
        failures.append(output.strip())

    if failures:
        print(f"SF-SEAM-R002: a seam/shim module exceeded its cap "
              f"(CC {MAX_CC}, {MAX_LINES} lines).\n", file=sys.stderr)
        print("\n".join(failures), file=sys.stderr)
        print(
            "\nThis file's only job is TRANSLATION. Logic that has grown here belongs on\n"
            "one side of the seam or the other. Every strangler post-mortem records the\n"
            "same ending: the temporary routing layer accumulated until deleting it was\n"
            "too frightening, and then it was permanent. Raising the cap is how that\n"
            "starts — move the logic instead.\n", file=sys.stderr)
        return 1

    print(f"SF-SEAM-R002: OK — {len(listed)} seam/shim module(s) within "
          f"CC {MAX_CC} / {MAX_LINES} lines.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
