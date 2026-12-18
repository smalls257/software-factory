"""Every content column of `agents` must cross the pin wire, or be a dated refusal.

Violation prevented: Silent Fallback. `skills` sat in the registry for a whole
slice without reaching the run. This binds the golden to the migration, so a
column added in 047 cannot quietly fail to cross.
"""
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = REPO_ROOT / "context-service" / "migrations" / "042_agents_registry.sql"
GOLDEN = REPO_ROOT / "scripts" / "gates" / "wire" / "agent_node_config.golden.json"
REFUSALS = REPO_ROOT / "scripts" / "gates" / "pin_uncompiled_columns.txt"

_COLUMN = re.compile(r"^\s{4}([a-z_]+)\s+(UUID|TEXT|INT|JSONB|BOOLEAN|TIMESTAMPTZ)\b")

# Columns whose content crosses the wire under a different name than the
# column itself. PinCompiler.BuildAgentNodeConfig (orchestrator/src/.../
# PinCompiler.cs) decomposes `prompt` into `system_prompt`/`task_prompt_template`
# and `model_binding` into `model`/`provider_id` on the NodeConfig record --
# a literal-name check would call these "missing" even though the content
# genuinely crosses. This is a documented fact about the decomposition, not a
# refusal of it: a column here fails the completeness check below unless ALL
# of its mapped keys are populated in the golden. `any()` would let half a
# decomposed column vanish forever with the ratchet still green -- e.g. if
# BuildAgentNodeConfig regressed and stopped emitting task_prompt_template,
# that is exactly the "declared column silently never reaches the run"
# failure this file exists to catch (I2's skills, B3's output_contract),
# just scoped to a sub-field of a column instead of a whole one.
_RENAMED_ON_CROSSING = {
    "prompt": ("system_prompt", "task_prompt_template"),
    "model_binding": ("model", "provider_id"),
}


def _crosses(column: str, golden: dict) -> bool:
    if column in golden:
        return bool(golden[column])
    mapped_keys = _RENAMED_ON_CROSSING.get(column)
    if not mapped_keys:
        return False
    return all(golden.get(key) for key in mapped_keys)


def _declared_columns() -> set[str]:
    body = MIGRATION.read_text().split("CREATE TABLE IF NOT EXISTS agents (", 1)[1]
    body = body.split(");", 1)[0]
    columns = {m.group(1) for line in body.splitlines() if (m := _COLUMN.match(line))}
    assert columns, f"parsed zero columns from {MIGRATION} — the parser has drifted from the DDL"
    return columns


def _refused() -> set[str]:
    lines = [ln.strip() for ln in REFUSALS.read_text().splitlines()]
    return {ln for ln in lines if ln and not ln.startswith("#")}


def _missing_columns(golden: dict) -> list[str]:
    return sorted(c for c in _declared_columns() - _refused() if not _crosses(c, golden))


def test_every_content_column_appears_in_the_golden_or_is_refused():
    golden = json.loads(GOLDEN.read_text())
    missing = _missing_columns(golden)
    assert not missing, (
        f"agents columns declared in 042 but absent from the pin wire golden: {missing}. "
        f"Either map them in PinCompiler.BuildAgentNodeConfig and regenerate the golden, "
        f"or add a dated line to {REFUSALS.relative_to(REPO_ROOT)}."
    )


def test_a_half_decomposed_column_still_counts_as_missing():
    """Pins the semantic a reviewer caught: `_crosses` must require ALL of a
    decomposed column's mapped keys, not ANY. Built entirely in-memory against
    a copy of the real golden -- the golden file on disk is never touched, and
    this walks `_RENAMED_ON_CROSSING`'s own contents rather than hardcoding
    one key, so it keeps working if the map grows."""
    golden = json.loads(GOLDEN.read_text())
    for column, mapped_keys in _RENAMED_ON_CROSSING.items():
        for blanked_key in mapped_keys:
            half_populated_golden = dict(golden)
            half_populated_golden[blanked_key] = None
            missing = _missing_columns(half_populated_golden)
            assert column in missing, (
                f"blanking {blanked_key!r} (one of {column!r}'s mapped keys) "
                f"did not surface {column!r} as missing — a regression that "
                f"drops only that key would ship silently"
            )


def test_a_null_valued_direct_column_still_counts_as_missing():
    """Pins the incident this file exists to catch: a column merely *present*
    in the golden with a null value has not actually crossed the wire.
    `_crosses` must check truthiness for direct (non-decomposed) columns too,
    not just presence. Walks the real declared/refused/decomposed columns
    rather than hardcoding one name, so it keeps working as the schema grows."""
    golden = json.loads(GOLDEN.read_text())
    direct_columns = _declared_columns() - _refused() - set(_RENAMED_ON_CROSSING)
    assert direct_columns, "no direct columns left to test against — schema drifted"
    for column in direct_columns:
        nulled_golden = dict(golden)
        nulled_golden[column] = None
        missing = _missing_columns(nulled_golden)
        assert column in missing, (
            f"nulling {column!r} in the golden did not surface it as missing — "
            f"a declared column that crosses as null would ship silently green"
        )


def test_refusal_list_has_no_fossils():
    golden = json.loads(GOLDEN.read_text())
    # Row facts are permanently refused and legitimately absent; a refused column
    # that has STARTED crossing means its line is spent.
    fossils = sorted(c for c in _refused() if c in golden and golden[c] is not None)
    assert not fossils, (
        f"columns listed in {REFUSALS.name} now cross the wire: {fossils}. "
        f"Delete their lines — an exception that no longer applies is a Fossil."
    )


def test_refusal_list_only_names_real_columns():
    unknown = sorted(_refused() - _declared_columns())
    assert not unknown, (
        f"{REFUSALS.name} lists columns that do not exist in 042: {unknown}. "
        f"A refusal for a column nobody has is a check with no subject."
    )
