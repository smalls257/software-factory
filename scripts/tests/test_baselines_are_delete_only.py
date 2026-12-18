"""Baselines and whitelists may only shrink — mechanically, not by convention.

Violation prevented: Paper Tiger. Without this, every ratchet in the catalog
degrades to "edit the number", and editing a number is cheaper than fixing code,
so it will happen — reliably, under deadline, by whoever is least able to argue
about it. A ratchet whose baseline is freely editable is not a ratchet; it is a
comment that happens to live in a .json file.

The check compares the working tree against the merge base, so it is scoped to
what THIS branch changed. Rewriting history is not the concern; quietly raising
a ceiling in a feature PR is.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WHITELIST = REPO_ROOT / ".lizard-whitelist.txt"
BASELINE = REPO_ROOT / "scripts" / "ratchet" / "legacy_baseline.json"
PIN_UNCOMPILED_COLUMNS = REPO_ROOT / "scripts" / "gates" / "pin_uncompiled_columns.txt"
MIRRORED_SOURCES = REPO_ROOT / "scripts" / "gates" / "mirrored_sources.txt"


def _base_ref() -> str | None:
    for ref in ("origin/main", "main"):
        probe = subprocess.run(["git", "rev-parse", "--verify", ref],
                               cwd=REPO_ROOT, capture_output=True, text=True)
        if probe.returncode == 0:
            merge_base = subprocess.run(["git", "merge-base", ref, "HEAD"],
                                        cwd=REPO_ROOT, capture_output=True, text=True)
            if merge_base.returncode == 0:
                return merge_base.stdout.strip()
    return None


def _at_base(rel: str, base: str) -> str | None:
    show = subprocess.run(["git", "show", f"{base}:{rel}"],
                          cwd=REPO_ROOT, capture_output=True, text=True)
    return show.stdout if show.returncode == 0 else None


def _entries(text: str) -> set[str]:
    return {ln.strip() for ln in text.splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")}


@pytest.fixture(scope="module")
def base() -> str:
    ref = _base_ref()
    if ref is None:
        pytest.skip("no merge base against main — nothing to compare")
    return ref


def test_complexity_whitelist_gained_no_entries(base):
    """A new CCN-15 offender must be FIXED, never exempted.

    The two worst entries in this file are the two rival runners Phase 3 must
    converge. If exemption were cheap, the converged runner would simply inherit
    an exemption and arrive as a CCN 40 God Method — the precise outcome the
    whole plan exists to prevent.
    """
    previous = _at_base(".lizard-whitelist.txt", base)
    if previous is None:
        pytest.skip("whitelist is new on this branch — nothing to compare")
    added = _entries(WHITELIST.read_text()) - _entries(previous)
    assert not added, (
        f"new .lizard-whitelist.txt entries: {sorted(added)}\n"
        f"This file is DELETE-ONLY. Extract named helpers until the function is "
        f"under CCN 15; do not exempt it. If a function is genuinely irreducible, "
        f"that is a design conversation for the PR, not a line in a whitelist."
    )


@pytest.mark.parametrize(
    "rel_path, path",
    [
        ("scripts/gates/pin_uncompiled_columns.txt", PIN_UNCOMPILED_COLUMNS),
        ("scripts/gates/mirrored_sources.txt", MIRRORED_SOURCES),
    ],
)
def test_refusal_manifest_gained_no_entries(base, rel_path, path):
    """Both manifests declare in their own header "THIS LIST MAY ONLY SHRINK" —
    a claim only a comment enforced until now. Adding a line to either is the
    cheapest way to make a declared-but-absent column or an unsanctioned copy
    go quietly green (see test_pin_wire_contract_columns.py and
    test_mirrored_sources_identical.py for what each line suppresses)."""
    previous = _at_base(rel_path, base)
    if previous is None:
        pytest.skip(f"{rel_path} is new on this branch — nothing to compare")
    added = _entries(path.read_text()) - _entries(previous)
    assert not added, (
        f"new {path.name} entries: {sorted(added)}\n"
        f"This file is DELETE-ONLY. A declared column or sanctioned copy must be "
        f"fixed, not exempted after the fact — that is the exact incident this "
        f"manifest exists to prevent."
    )


def test_legacy_baseline_is_deleted():
    """Phase 3 exit deleted legacy_baseline.json outright; it must stay gone."""
    assert not BASELINE.exists(), (
        "scripts/ratchet/legacy_baseline.json was re-introduced. Phase 3 "
        "requires all legacy coupling metrics to stay at 0 without a baseline file."
    )
