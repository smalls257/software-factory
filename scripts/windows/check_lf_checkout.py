#!/usr/bin/env python3
"""Fail when a file a Linux container or shell executes was checked out with CRLF or a BOM.

Violation prevented: Silent Fallback by line ending. Git for Windows converts to CRLF by default,
and the first sign is a container that dies with "/bin/bash^M: bad interpreter". The CI job checks
out with core.autocrlf=true, which is exactly the clone a Windows user makes, so .gitattributes
is proven against the real thing instead of trusted.

Usage: python scripts/windows/check_lf_checkout.py [--root <repo-root>]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path, PurePosixPath

BOM = b"\xef\xbb\xbf"


def is_linux_executed(relative: str) -> bool:
    path = PurePosixPath(relative)
    name = path.name
    return (name.endswith((".sh", ".dockerignore")) or name.startswith(("Dockerfile", "entrypoint"))
            or path.parts[:2] == ("scripts", "hooks"))


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True)
    return [p for p in out.stdout.decode("utf-8").split("\0") if p]


def defect(content: bytes) -> str | None:
    if content.startswith(BOM):
        return "starts with a UTF-8 BOM"
    return "contains CRLF line endings" if b"\r\n" in content else None


def find_defects(root: Path) -> list[str]:
    checked = [p for p in tracked_files(root) if is_linux_executed(p) and (root / p).is_file()]
    found = ((p, defect((root / p).read_bytes())) for p in checked)
    return [f"{path}: {problem}" for path, problem in found if problem]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    root = Path(parser.parse_args().root).resolve()
    defects = find_defects(root)
    for line in defects:
        print(f"check_lf_checkout: {line}", file=sys.stderr)
    checked_total = sum(is_linux_executed(p) for p in tracked_files(root))
    print(f"check_lf_checkout: {checked_total} Linux-executed files inspected, {len(defects)} defective")
    return 1 if defects or checked_total == 0 else 0


if __name__ == "__main__":
    sys.exit(main())
