"""Enforces the DSL/loader seam (composition-core slice 3, task B).

`factory_sdk` is imported at RUNTIME by `factory/temporal_activities/__init__.py`
and `factory/function_loader.py` (see those modules' imports of `factory_sdk`).
If the dependency-heavy half (httpx for HTTP, and — should either ever be
added — temporalio/redis/asyncpg) leaks into the DSL modules those runtime
callers reach, `pip install factory-sdk` starts dragging in packages an
author publishing a Loop from their laptop has no reason to need, and the
worker's runtime import surface grows with it.

This test walks every `.py` file under `factory_sdk/dsl/` and parses its
import statements with `ast` (no execution, so it also catches an import
guarded by `if TYPE_CHECKING` — those still leak the dependency into anyone
running mypy/pyright over this package, and are exactly the kind of "looks
clean, isn't" the Sensor principle exists to catch). Because every module
that matters lives inside this one directory, scanning the directory *is*
walking the transitive closure — a DSL module that imports another DSL
module which imports httpx is still caught, because the second module's own
file is scanned too.
"""

from __future__ import annotations

import ast
from pathlib import Path

DSL_DIR = Path(__file__).resolve().parents[2] / "src" / "factory_sdk" / "dsl"

# The concrete list the task brief names: "no httpx, no Temporal, no Redis,
# no asyncpg". Not click/pydantic — those are the author's own dependency
# choice at publish time in factory_sdk's pyproject.toml, not a loader-only
# concern like a network client or a workflow engine.
FORBIDDEN_TOP_LEVEL_MODULES = frozenset({"httpx", "temporalio", "redis", "asyncpg"})


def _imported_top_level_modules(source: str) -> set[str]:
    """Every top-level module name a file imports, via `import x` or
    `from x import y` (including `from x.y.z import ...`, where the
    top-level module is `x`).
    """
    tree = ast.parse(source)
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module.split(".")[0])
    return modules


def _dsl_python_files() -> list[Path]:
    return sorted(DSL_DIR.rglob("*.py"))


def test_dsl_directory_is_not_empty():
    # A passing "no forbidden imports" result over zero files would be a
    # vacuous pass — assert the walk actually covers real modules.
    files = _dsl_python_files()
    assert len(files) >= 5, f"expected the DSL package here; found {files}"


def test_dsl_modules_have_no_runtime_dependencies():
    offenders: dict[str, set[str]] = {}
    for path in _dsl_python_files():
        found = _imported_top_level_modules(path.read_text())
        bad = found & FORBIDDEN_TOP_LEVEL_MODULES
        if bad:
            offenders[str(path.relative_to(DSL_DIR))] = bad

    assert not offenders, (
        "DSL modules must stay dependency-light (no httpx/temporalio/redis/"
        f"asyncpg) — offending imports found: {offenders}"
    )


def test_prove_the_check_can_fail(tmp_path, monkeypatch):
    """Prove-it-can-fail step: point the scanner at a throwaway copy of the
    DSL directory with `import httpx` injected into one module, and assert
    the check goes RED. Run manually to see the failure; kept in the suite
    (rather than deleted after the RED was observed) as a regression guard
    against the scanner itself silently stopping seeing anything.
    """
    shadow_dir = tmp_path / "dsl"
    shadow_dir.mkdir()
    (shadow_dir / "tainted.py").write_text("import httpx\n\ndef f():\n    return httpx\n")

    found = _imported_top_level_modules((shadow_dir / "tainted.py").read_text())
    assert found & FORBIDDEN_TOP_LEVEL_MODULES == {"httpx"}, (
        "the scanner itself failed to detect an injected `import httpx` — "
        "test_dsl_modules_have_no_runtime_dependencies would pass vacuously"
    )
