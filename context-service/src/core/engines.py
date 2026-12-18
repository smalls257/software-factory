"""Engine vocabulary the registry enforces: which engine ids exist, what a provider's
`engines` map must look like, and which legacy extensions run on any engine.

WHY HERE (Buffer): publish rules, provider upsert and pin cut all need the same
answer to "is this a real engine id?". Keeping it a pure module means each can be
tested with no database, and a third engine is a one-line change in one place.
Ids are neutral on purpose; a vendor name here would make every engine swap a code edit.
"""
from __future__ import annotations

KNOWN_ENGINES: tuple[str, ...] = ("pi", "cli")

# The four extension paths the starter kit shipped before the neutral contract. The
# worker holds a frozen schema for each (design section 6, item 2), so these agents
# run on either engine; any other extension path is pi-only.
SHIPPED_LEGACY_EXTENSIONS: frozenset[str] = frozenset({
    "factory/extensions/src/coder.ts",
    "factory/extensions/src/test_writer.ts",
    "factory/extensions/src/reviewer.ts",
    "factory/extensions/src/ticket_triager.ts",
})

# Names a run chooses for itself (where it executes, on which engine, and whether a failed
# sandbox is kept for a person). A loop slot with one of these names would let a published
# loop version freeze the choice that must stay per-run.
RESERVED_RUN_PARAMS: frozenset[str] = frozenset({"engine", "sandbox_mode", "keep_sandbox_on_failure"})


def unknown_engine_ids(names) -> list[str]:
    """Every entry of `names` that is not a known engine id, in input order."""
    return [str(name) for name in names if name not in KNOWN_ENGINES]


def provider_engines_problem(engines) -> str | None:
    """Why a provider's `engines` map cannot be stored, or None when it can."""
    if not isinstance(engines, dict):
        return "engines must be an object keyed by engine id"
    unknown = unknown_engine_ids(engines)
    if unknown:
        return f"engines names {unknown}, which are not one of {list(KNOWN_ENGINES)}"
    return next((p for p in map(_block_problem, engines.items()) if p), None)


def _block_problem(entry: tuple[str, object]) -> str | None:
    engine, block = entry
    if not isinstance(block, dict):
        return f"engines.{engine} must be an object"
    if not isinstance(block.get("env_vars", {}), dict):
        return f"engines.{engine}.env_vars must be an object"
    if engine == "cli" and not str(block.get("bin") or "").strip():
        return "engines.cli.bin is required: the worker takes the binary name from the registry"
    return None
