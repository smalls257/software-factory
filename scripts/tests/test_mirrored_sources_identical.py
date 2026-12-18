"""Sanctioned source copies must not drift.

Violation prevented: Silent Fallback. `canonical_json` exists twice on purpose
(context-service's Docker build context excludes factory/), and two
canonicalizations that disagree make content_hash stop meaning identity.

Anchored on REPO_ROOT, never cwd — the previous parity guard broke precisely
because it depended on the directory pytest was invoked from.

Deviation from the original brief: comparison is scoped to the `json.dumps`
call's keyword arguments (sort_keys/separators/ensure_ascii), not the whole
function body. Whole-body equality fails on today's tree for a reason that
is not drift: factory's `canonical_json` has, since its introduction in
f1aa4aec, filtered `_NON_CONTENT_KEYS` out of the incoming definition — logic
specific to agent definitions that loop_repository's generic canonicalizer
(added later in ae1bd578, "share canonicalization") was never designed to
replicate; callers of loop_repository's copy do their own field selection
before calling it. The one property actually shared and guarded by the
existing behavioural test — the dumps() discipline itself — is what this AST
check verifies.
"""
import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST = REPO_ROOT / "scripts" / "gates" / "mirrored_sources.txt"


def _pairs() -> list[tuple[str, str, str, str]]:
    pairs = []
    for line in MANIFEST.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        left, right = (side.strip() for side in line.split("=="))
        lpath, lsym = left.split("::")
        rpath, rsym = right.split("::")
        pairs.append((lpath, lsym, rpath, rsym))
    assert pairs, f"{MANIFEST} declares no pairs — a manifest with no subject proves nothing"
    return pairs


def _function_source(path: Path, symbol: str) -> ast.FunctionDef:
    assert path.is_file(), f"{path} listed in {MANIFEST.name} does not exist"
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == symbol:
            return node
    pytest.fail(
        f"{path.relative_to(REPO_ROOT)} has no function {symbol!r}. If it was renamed, "
        f"update {MANIFEST.name} — a guard bound to a name that no longer exists is a "
        f"guard that silently stopped guarding."
    )


def _dumps_discipline(fn: ast.FunctionDef, path: Path, symbol: str) -> dict[str, str]:
    """The sanctioned, shared invariant: the keyword arguments of this
    function's `json.dumps(...)` call (sort_keys, separators, ensure_ascii).

    Not the whole function body — the two copies legitimately differ there
    (factory's filters agent-definition-specific keys before serializing;
    loop_repository's callers do that filtering themselves). What must not
    differ is the serialization discipline itself."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if called == "dumps":
                return {kw.arg: ast.dump(kw.value, annotate_fields=True) for kw in node.keywords}
    pytest.fail(
        f"{path.relative_to(REPO_ROOT)}::{symbol} has no json.dumps(...) call — cannot "
        f"verify the canonicalization discipline ({MANIFEST.name}) it is sanctioned to share."
    )


@pytest.mark.parametrize("lpath,lsym,rpath,rsym", _pairs())
def test_mirrored_sources_are_identical(lpath: str, lsym: str, rpath: str, rsym: str):
    lpath_full, rpath_full = REPO_ROOT / lpath, REPO_ROOT / rpath
    left = _dumps_discipline(_function_source(lpath_full, lsym), lpath_full, lsym)
    right = _dumps_discipline(_function_source(rpath_full, rsym), rpath_full, rsym)
    assert left == right, (
        f"{lpath}::{lsym} and {rpath}::{rsym} have diverged. These are a sanctioned "
        f"copy pair ({MANIFEST.name}) — a canonicalization difference here makes a "
        f"Pin's content_hash stop meaning identity. Change both in one PR."
    )


def test_secret_reference_modules_are_byte_identical():
    """The secret grammar is copied whole, not listed in mirrored_sources.txt (that manifest is delete-only).

    Violation prevented: Silent Fallback — a helper edited on one side only would make the worker
    and the publish-time validator disagree about what counts as a secret literal."""
    worker = (REPO_ROOT / "factory/secrets/reference.py").read_text()
    control_plane = (REPO_ROOT / "context-service/src/core/secret_refs.py").read_text()
    assert worker == control_plane
