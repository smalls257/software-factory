"""Invariant gate for repeat-loop runs: did a run repeat, carry, and stop the
way its pin declared?

Reads back, from Postgres, the cycle count, the terminator's own reason, the
repeated node sequence, and any dropped events, and compares them alongside the
observed carry's key set against the pin's declared repeat expectations.

The driver is asyncpg, which is what this project installs. The pure half
below is importable with no driver at all; the CLI half defers its import.
Run this against a real database and watch it go red on a deliberately
mismatched run before trusting it green.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class RepeatRunFacts:
    """One run's cycle-level facts, already loaded — comparison never touches a
    database, so it can be exhaustively unit-tested."""

    run_id: str
    cycles_completed: int | None
    termination_reason: str | None
    node_sequence: list[str]
    carry_keys: list[str]
    dropped_events: int


@dataclass(frozen=True)
class ExpectedRepeat:
    cycles: int
    termination_reason: str
    cycle_sequence: list[str]
    declared_outputs: list[str]


def check_repeat_invariants(facts: RepeatRunFacts, expected: ExpectedRepeat) -> list[str]:
    """Every divergence from what the pin declared; empty means the run
    repeated, carried and stopped as declared."""
    if facts.cycles_completed is None:
        # NULL is "not measured" (migration 43), not zero. Reading it as a
        # number would let an unmeasured run satisfy a cycle expectation.
        raise ValueError(f"run {facts.run_id} has no cycles_completed — not a valid subject")
    checks = (
        _check_cycles(facts, expected),
        _check_termination_reason(facts, expected),
        _check_node_sequence(facts, expected),
        _check_carry(facts, expected),
        _check_dropped_events(facts),
    )
    return [divergence for divergence in checks if divergence is not None]


def _check_cycles(facts: RepeatRunFacts, expected: ExpectedRepeat) -> str | None:
    if facts.cycles_completed == expected.cycles:
        return None
    return f"cycles_completed: expected {expected.cycles}, got {facts.cycles_completed}"


def _check_termination_reason(facts: RepeatRunFacts, expected: ExpectedRepeat) -> str | None:
    if facts.termination_reason == expected.termination_reason:
        return None
    return (
        f"termination_reason: expected {expected.termination_reason!r}, got "
        f"{facts.termination_reason!r} — a converged run and an exhausted one can share "
        "a cycle count and mean different things"
    )


def _check_node_sequence(facts: RepeatRunFacts, expected: ExpectedRepeat) -> str | None:
    want = expected.cycle_sequence * expected.cycles
    if facts.node_sequence == want:
        return None
    return f"node_sequence: expected {want!r}, got {facts.node_sequence!r}"


def _check_carry(facts: RepeatRunFacts, expected: ExpectedRepeat) -> str | None:
    leaked = sorted(set(facts.carry_keys) - set(expected.declared_outputs))
    if not leaked:
        return None
    return (
        f"carry: undeclared field(s) survived the cycle boundary: {', '.join(leaked)} — "
        "declared outputs are exactly what crosses"
    )


def _check_dropped_events(facts: RepeatRunFacts) -> str | None:
    if facts.dropped_events == 0:
        return None
    return f"dropped_events: {facts.dropped_events} — the run's event record is incomplete"


async def load_repeat_run_facts(conn, run_id: str, carry_keys: list[str]) -> RepeatRunFacts:
    """Load one run's cycle-level facts from Postgres.

    `carry_keys` is supplied by the caller rather than read from a table: the
    carry lives in workflow state between cycles and is never persisted. The
    live runbook reads it from the final cycle child's result payload. A
    version derived from an already-compared column would add no
    discriminating power — the defect this gate exists to catch.
    """
    row = await conn.fetchrow(
        "SELECT cycles_completed, termination_reason, dropped_events "
        "FROM runs WHERE id = $1",
        run_id,
    )
    if row is None:
        raise ValueError(f"no run found with id {run_id}")
    steps = await conn.fetch(
        "SELECT node_name FROM run_steps WHERE run_id = $1 ORDER BY started_at", run_id,
    )
    if not steps:
        raise ValueError(f"run {run_id} has no recorded run_steps")
    return RepeatRunFacts(
        run_id=run_id,
        cycles_completed=row["cycles_completed"],
        termination_reason=row["termination_reason"],
        node_sequence=[step["node_name"] for step in steps],
        carry_keys=carry_keys,
        dropped_events=row["dropped_events"] or 0,
    )


def parse_argv(argv: list[str]) -> tuple[str, ExpectedRepeat, list[str]] | str:
    """Parse the CLI into (run_id, expectation, OBSERVED carry keys), or a
    usage string explaining what is missing.

    The observed carry is a separate, required argument and never defaults to
    the declared outputs. An earlier version passed `expected.declared_outputs`
    in as the carry, which made `_check_carry` compute a set difference against
    itself: always empty, so the one invariant that catches an undeclared field
    crossing a cycle boundary could not fail, on any run. The live acceptance
    caught it by trying to drive that check red and finding no input could.
    Read the carry from the final cycle child's result payload (the runbook)
    and pass it here; there is deliberately no default, because a defaulted
    carry is indistinguishable from a green one.
    """
    if len(argv) < 6:
        return (
            f"usage: {argv[0]} <run_id> <expected_cycles> <termination_reason> "
            "<cycle_sequence_csv> <observed_carry_keys_csv> [declared_output ...]"
        )

    run_id, cycles, reason, sequence_csv, carry_csv, *declared = argv[1:]
    if not declared:
        return "at least one declared output is required — a repeat loop declares what it carries"
    if not cycles.isdigit():
        return f"expected_cycles must be a non-negative integer, got {cycles!r}"

    expected = ExpectedRepeat(
        cycles=int(cycles), termination_reason=reason,
        cycle_sequence=sequence_csv.split(","), declared_outputs=list(declared),
    )
    # An empty csv means "the carry crossed nothing", which is a real
    # observation and must stay distinguishable from an unsplit empty string.
    observed_carry = [key for key in carry_csv.split(",") if key]
    return run_id, expected, observed_carry


def main(argv: list[str]) -> int:
    parsed = parse_argv(argv)
    if isinstance(parsed, str):
        print(parsed, file=sys.stderr)
        return 2
    run_id, expected, observed_carry = parsed

    import asyncio
    import os

    dsn = os.environ.get("FACTORY_RETENTION_POSTGRES_DSN")
    if not dsn:
        print("FACTORY_RETENTION_POSTGRES_DSN is not set", file=sys.stderr)
        return 2

    divergences = asyncio.run(_run_check(dsn, run_id, expected, observed_carry))
    for divergence in divergences:
        print(divergence)
    return 1 if divergences else 0


async def _run_check(
    dsn: str, run_id: str, expected: ExpectedRepeat, observed_carry: list[str]
) -> list[str]:
    import asyncpg  # deferred: keeps the pure half importable with no driver installed

    conn = await asyncpg.connect(dsn)
    try:
        facts = await load_repeat_run_facts(conn, run_id, observed_carry)
    finally:
        await conn.close()
    return check_repeat_invariants(facts, expected)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
