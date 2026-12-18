"""One-time operator export: move stored secret values to the worker's secrets file.

    python -m src.tools.export_stored_secrets >> ~/.software-factory/worker-secrets.env

Violation prevented: Silent Fallback. Rewriting stored keys to references before the operator holds
the values would destroy the only copy. So the order is fixed inside one transaction: record each
value's hash, write the values to stdout and flush, and only then apply migration 060. A failed
write rolls everything back. Values go to stdout only; stderr and logs carry names, never values.
This runs against the database directly, before the new service boots.
"""
from __future__ import annotations

import argparse
import asyncio
import re
import sys
from enum import Enum
from pathlib import Path
from typing import TextIO

import asyncpg

from ..config import Settings
from ..core.secret_refs import SECRET_NAME
from ..core.secret_view import generated_secret_name
from .export_digest import ExportDigest
from .pin_literals_adopt import adopt_pin_literals
from .stored_literals import StoredLiteral, pin_literals, registry_literals

_MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
_PLAIN_VALUE = re.compile(r"^[^\s\"'#\\$`]*$")
_LEDGER_SQL = (
    "INSERT INTO secret_exports (owner_kind, owner_id, env_key, secret_name, value_sha256) VALUES ($1, $2, $3, $4, $5) "
    "ON CONFLICT (owner_kind, owner_id, env_key) DO UPDATE SET secret_name = EXCLUDED.secret_name, "
    "value_sha256 = EXCLUDED.value_sha256, exported_at = now()"
)


class PinLiterals(Enum):
    """What to do with a literal frozen in a pin that no stored row holds."""

    REPORT = "report"
    ADOPT = "adopt"


class ExportRefused(Exception):
    """The export cannot proceed safely; nothing was written."""


async def _record_ledger(conn, named, digest: ExportDigest) -> None:
    for literal, name in named:
        await conn.execute(_LEDGER_SQL, literal.owner_kind, literal.owner_id, literal.env_key, name, digest.of(literal.value))


async def _adopt_pins_if_asked(conn, out: TextIO, err: TextIO, pins: PinLiterals, renames: dict[str, str], named) -> int:
    if pins is not PinLiterals.ADOPT:
        return 0
    write_line = lambda name, value: out.write(env_line(name.upper(), value) + "\n")
    return await adopt_pin_literals(conn, out, err, renames, {name for _, name in named}, write_line)


async def export_stored_secrets(
    conn, out: TextIO, err: TextIO, renames: dict[str, str] | None = None, pins: PinLiterals = PinLiterals.REPORT,
) -> int:
    """Export every stored literal; returns how many distinct secrets were written to `out`."""
    await conn.execute(_migration_sql("059"))
    named = _assign_names(await registry_literals(conn), renames or {})
    digest = ExportDigest()
    async with conn.transaction():
        await digest.install(conn)
        await _record_ledger(conn, named, digest)
        _write_values(out, named)
        await conn.execute(_migration_sql("060"))
        adopted = await _adopt_pins_if_asked(conn, out, err, pins, renames or {}, named)
    await _report(conn, err, named)
    return len({name for _, name in named}) + adopted


def env_line(name: str, value: str) -> str:
    """`NAME=value`, double-quoted with escapes when the value would break a one-line dotenv entry."""
    if _PLAIN_VALUE.match(value):
        return f"{name}={value}"
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return f'{name}="{escaped}"'


def _assign_names(literals: list[StoredLiteral], renames: dict[str, str]) -> list[tuple[StoredLiteral, str]]:
    for rename_target in renames.values():
        if not SECRET_NAME.match(rename_target):
            raise ExportRefused(f"rename target {rename_target!r} is not a valid secret name ([A-Za-z][A-Za-z0-9_]{{0,63}})")
    named = [(lit, renames.get(lit.path) or _generated(lit)) for lit in literals]
    _refuse_name_collisions(named)
    return named


def _generated(literal: StoredLiteral) -> str:
    owner = f"mcp_{literal.owner_id}" if literal.owner_kind == "mcp" else literal.owner_id
    return generated_secret_name(owner, literal.env_key)


def _refuse_name_collisions(named: list[tuple[StoredLiteral, str]]) -> None:
    seen: dict[str, str] = {}
    for literal, name in named:
        if seen.setdefault(name, literal.value) != literal.value:
            raise ExportRefused(f"two different values would both be named {name}; rename one with --rename")


def _write_values(out: TextIO, named: list[tuple[StoredLiteral, str]]) -> None:
    for line in dict.fromkeys(env_line(name.upper(), literal.value) for literal, name in named):
        out.write(line + "\n")
    out.flush()


async def _report(conn, err: TextIO, named: list[tuple[StoredLiteral, str]]) -> None:
    for literal, name in named:
        err.write(f"exported {literal.path} -> {name} ({name.upper()})\n")
    exported = {(l.owner_kind, l.owner_id, l.env_key, l.value) for l, _ in named}
    for pin, literal in await pin_literals(conn):
        if (literal.owner_kind, literal.owner_id, literal.env_key, literal.value) not in exported:
            err.write(f"NOT exported: pin {pin} still holds a value for {literal.path} that no stored row has; migration 061 will refuse to boot; re-run with --pin-literals adopt\n")


def _migration_sql(prefix: str) -> str:
    return next(_MIGRATIONS.glob(f"{prefix}_*.sql")).read_text()


def _parse_renames(pairs: list[str]) -> dict[str, str]:
    renames = dict(pair.split("=", 1) for pair in pairs if "=" in pair)
    if len(renames) != len(pairs):
        raise ExportRefused("--rename expects KIND/OWNER/ENV_KEY=name")
    return renames


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rename", action="append", default=[], metavar="KIND/OWNER/ENV_KEY=name")
    parser.add_argument(
        "--pin-literals", choices=[mode.value for mode in PinLiterals], default=PinLiterals.REPORT.value,
        help="adopt: also export literals only a pin holds, and point those pins at references",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    if sys.stdout.isatty():
        print("refusing to print secret values to a terminal; redirect stdout to the worker secrets file", file=sys.stderr)
        return 2
    args = _parser().parse_args(argv)
    try:
        return asyncio.run(_run(_parse_renames(args.rename), PinLiterals(args.pin_literals)))
    except ExportRefused as exc:
        print(f"export refused: {exc}", file=sys.stderr)
        return 2


async def _run(renames: dict[str, str], pins: PinLiterals) -> int:
    conn = await asyncpg.connect(Settings().postgres_url)
    try:
        count = await export_stored_secrets(conn, sys.stdout, sys.stderr, renames, pins)
    finally:
        await conn.close()
    print(f"{count} secret(s) exported", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
