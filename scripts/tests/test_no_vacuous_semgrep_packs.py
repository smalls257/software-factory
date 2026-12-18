"""No semgrep pack may scan zero targets.

Violation prevented: Silent Fallback. A rule file whose `paths.include` matches
nothing reports "0 findings, scan completed successfully, exit 0" — byte-identical
to a clean tree. The enforcement system degrades to "no enforcement" and says
nothing, which is the definition of the failure.

This is the second of the two banned failure directions. Red-from-birth teaches
bypass and is noticed immediately; green-because-vacuous teaches false confidence
and is noticed only by an audit. This repo already has one instance —
.semgrep/factory/tests.yaml, ten rules that have never been able to fire — found
only because a planted-violation test refused to go red.

The test is deliberately about TARGET COUNT, not finding count. A pack with zero
findings may be doing its job perfectly; a pack with zero TARGETS cannot be.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SEMGREP_DIR = REPO_ROOT / ".semgrep"
EXCEPTIONS_FILE = REPO_ROOT / "scripts" / "gates" / "vacuous_packs.txt"

# What each pack is pointed at in CI / the pre-build gate. A pack scanned against
# the wrong root would report zero targets for a reason that is not its fault, so
# the mapping is explicit rather than guessed.
PACK_TARGETS = {
    "context-service": ["context-service"],
    "factory": ["factory"],
    "sandbox": ["factory"],
    "sdk-runtime": ["sdk", "factory"],
    "orchestrator": ["orchestrator/src"],
    "migrations": ["context-service/migrations"],
    "vocabulary": ["factory", "context-service", "sdk"],
}


def _rule_files() -> list[Path]:
    return sorted(p for p in SEMGREP_DIR.rglob("*.yaml") if p.is_file())


def _targets_scanned(rule_file: Path, targets: list[str]) -> int:
    proc = subprocess.run(
        ["semgrep", "scan", "--config", str(rule_file), *targets,
         "--metrics=off", "--json", "-q"],
        cwd=REPO_ROOT, capture_output=True, text=True,
    )
    payload = json.loads(proc.stdout)
    # `paths.scanned` is the authoritative list of files semgrep actually read.
    return len(payload.get("paths", {}).get("scanned", []))


@pytest.fixture(scope="module", autouse=True)
def _require_semgrep():
    if shutil.which("semgrep") is None:
        pytest.skip("semgrep not installed")


@pytest.mark.parametrize("rule_file", _rule_files(), ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_pack_scans_at_least_one_target(rule_file: Path):
    rel = str(rule_file.relative_to(REPO_ROOT))
    surface = rule_file.parent.name
    targets = PACK_TARGETS.get(surface)
    if targets is None:
        pytest.fail(
            f"{rel} lives in an unmapped surface {surface!r}. Add it to PACK_TARGETS "
            f"with the paths CI actually scans it against, or this test silently "
            f"stops covering the new pack."
        )

    scanned = _targets_scanned(rule_file, targets)
    assert scanned > 0, (
        f"{rel} scans ZERO targets against {targets}. Its rules can never fire, so "
        f"it reports success identically to a clean scan.\n"
        f"Most likely cause: `paths.include` points at a path that does not exist, "
        f"or at a test directory — semgrep's DEFAULT .semgrepignore skips test paths, "
        f"so `include: '**/tests/'` scans nothing.\n"
        f"Fix the include or retire the dead pack."
    )


def test_vacuous_exception_list_is_retired():
    """All grandfathered vacuous packs are resolved; vacuous_packs.txt must stay deleted."""
    assert not EXCEPTIONS_FILE.exists(), (
        f"{EXCEPTIONS_FILE.relative_to(REPO_ROOT)} was re-introduced. Fix vacuous "
        f"semgrep packs directly instead of grandfathering zero-target rules."
    )
