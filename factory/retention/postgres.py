"""Delete old completed runs + their dependent rows, plus aux timestamped
tables, from the orchestrator's Postgres DB."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Protocol

logger = logging.getLogger(__name__)

AUX_TABLES: list[tuple[str, str]] = [
    ("attention_items", "created_at"),
    ("quality_snapshots", "created_at"),
    ("webhook_events", "received_at"),
    ("run_inline_sources", "created_at"),
]

_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


def _safe_ident(name: str) -> str:
    # Guards against SQL identifier injection if AUX_TABLES ever gets external input.
    if not _IDENT_RE.match(name):
        raise ValueError(f"unsafe identifier: {name!r}")
    return name


class _ConnLike(Protocol):
    def execute(self, sql: str, params: tuple) -> object: ...
    def commit(self) -> None: ...


def prune_postgres(connection: _ConnLike, days: int, now: datetime | None = None) -> int:
    """Top-level: prune completed-run rows then aux tables. Returns total deleted.
    In-flight runs (completed_at IS NULL) are preserved regardless of age."""
    fallback_now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff_iso = ((now or fallback_now) - timedelta(days=days)).isoformat()
    deleted = _prune_runs_and_dependents(connection, cutoff_iso)
    deleted += _prune_aux_tables(connection, cutoff_iso)
    connection.commit()
    return deleted


def _prune_runs_and_dependents(connection: _ConnLike, cutoff_iso: str) -> int:
    # run_steps has no ON DELETE CASCADE — delete them first.
    steps = _rowcount(connection.execute(
        "DELETE FROM run_steps WHERE run_id IN ("
        "  SELECT id FROM runs WHERE completed_at IS NOT NULL AND started_at < ?"
        ")",
        (cutoff_iso,),
    ))
    runs = _rowcount(connection.execute(
        "DELETE FROM runs WHERE completed_at IS NOT NULL AND started_at < ?",
        (cutoff_iso,),
    ))
    logger.info("retention.postgres: pruned %d runs + %d run_steps older than %s",
                runs, steps, cutoff_iso)
    return runs + steps


def _prune_aux_tables(connection: _ConnLike, cutoff_iso: str) -> int:
    # A missing table (migrations not yet run) must not abort the sweep — log and continue.
    total = 0
    for table, column in AUX_TABLES:
        total += _prune_one_aux_table(connection, table, column, cutoff_iso)
    return total


def _prune_one_aux_table(connection: _ConnLike, table: str, column: str, cutoff_iso: str) -> int:
    try:
        sql = f"DELETE FROM {_safe_ident(table)} WHERE {_safe_ident(column)} < ?"
        cur = connection.execute(sql, (cutoff_iso,))
    except Exception:
        logger.warning("retention.postgres: skip %s (missing or not usable)",
                       table, exc_info=True)
        return 0
    n = _rowcount(cur)
    logger.info("retention.postgres: pruned %d rows from %s", n, table)
    return n


def _rowcount(cursor) -> int:
    rc = getattr(cursor, "rowcount", 0) or 0
    return rc if rc >= 0 else 0
