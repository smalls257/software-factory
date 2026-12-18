"""autonomous_coder was a shim with no catalog row, still named by three defaults.

Tasks created through any of them failed at catalog resolution. This guard fails
if the dead name comes back. autonomous_coder_python is a real blueprint and is
deliberately excluded.

Banning a name creates a documentation problem: the retirement cannot be
explained in prose without writing the banned name at least once. The lines
that do so are allowlisted by exact content below — not by excluding their
files — so any *other*, unreviewed reappearance of the name still fails.
"""
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEAD_ALIAS = "autonomous" + "_coder"
LIVE_BLUEPRINT = DEAD_ALIAS + "_python"
SELF = "factory/tests/test_no_alias_blueprints.py"

HISTORICAL_ALLOWLIST: dict[str, tuple[str, ...]] = {
    # Retirement commentary that has to name the thing it retired. Line-scoped,
    # not path-excluded — any other line in these files mentioning the dead
    # alias (e.g. a reintroduced live reference) must still fail the guard.
    "scripts/gates/seam_files.txt": (
        "# retired the autonomous_coder alias by DELETING the shim and repointing its three",
    ),
}


def _mentions_the_dead_alias(repo_path: str) -> bool:
    text = (REPO / repo_path).read_text()
    # Blank out the live blueprint name first; whatever remains is a real hit.
    text = text.replace(LIVE_BLUEPRINT, "")
    for allowed_line in HISTORICAL_ALLOWLIST.get(repo_path, ()):
        text = text.replace(allowed_line, "")
    return DEAD_ALIAS in text


def test_the_dead_alias_has_no_live_references():
    proc = subprocess.run(
        ["git", "grep", "-l", DEAD_ALIAS, "--", ".",
         f":!{SELF}", ":!.[c]laude"],  # bracketed so this file does not name the engine vendor itself
        cwd=REPO, capture_output=True, text=True,
    )
    # git grep exits 1 for "no matches" — that IS the pass case. Any other
    # nonzero exit (bad pathspec, git missing, cwd not a repo, ...) must fail
    # loud: silently treating it as "no offenders" is the green-because-vacuous
    # failure this repo already calls out in scripts/gates/seam_files.txt.
    assert proc.returncode in (0, 1), (
        f"git grep failed (exit {proc.returncode}), cannot verify the guard: {proc.stderr}"
    )
    # git grep only sees tracked content — a reintroduction that is added but
    # never `git add`-ed would escape this guard. Accepted limitation: CI and
    # pre-commit both operate on tracked/staged content too.
    tracked = proc.stdout.splitlines()
    offenders = [p for p in tracked if _mentions_the_dead_alias(p)]
    assert not offenders, f"dead blueprint alias still referenced in: {offenders}"
