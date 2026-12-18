"""context-service and the orchestrator share one database.

Both used to create a table called schema_migrations with different schemas and
different version formats; whichever booted first won, and the other hard-errored
on every read/write against a table it did not own (not a silent misread — see
main.py::_seed_ledger_from_shared_table for the corrected diagnosis). context-service
now owns context_schema_migrations. Only functions named _seed* may reference the
legacy table name, and only to seed context_schema_migrations from it once.
"""
from pathlib import Path

MAIN = Path(__file__).resolve().parents[1] / "src" / "main.py"
CONTEXT_LEDGER = "context_" + "schema_migrations"
SEED_FUNCTION_PREFIX = "_seed"


def _function_ranges(source_lines: list[str]) -> list[tuple[int, int, str]]:
    """(start, end, name) for every top-level def/async def in source_lines."""
    starts = [
        (i, line.split("(")[0].split()[-1])
        for i, line in enumerate(source_lines)
        if line.startswith("def ") or line.startswith("async def ")
    ]
    ranges = []
    for idx, (start, name) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(source_lines)
        ranges.append((start, end, name))
    return ranges


def _lines_outside_seed_functions(source: str) -> list[str]:
    lines = source.splitlines()
    seed_line_numbers = {
        i
        for start, end, name in _function_ranges(lines)
        if name.startswith(SEED_FUNCTION_PREFIX)
        for i in range(start, end)
    }
    return [line for i, line in enumerate(lines) if i not in seed_line_numbers]


def test_context_service_owns_its_own_ledger_table():
    source = MAIN.read_text()
    assert CONTEXT_LEDGER in source


def test_context_service_never_touches_the_orchestrator_ledger_outside_the_seed():
    non_seed_lines = _lines_outside_seed_functions(MAIN.read_text())
    orphaned = [
        line for line in non_seed_lines
        if "schema_migrations" in line and CONTEXT_LEDGER not in line
    ]
    assert not orphaned, f"references the orchestrator's ledger outside the seed: {orphaned}"
