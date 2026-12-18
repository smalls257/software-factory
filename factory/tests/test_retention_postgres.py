"""Postgres pruner deletes completed runs older than the window (+ their
dependents) and all rows older than the window from timestamped aux tables.
Uses SQLite in-memory to stay dependency-free."""
import sqlite3
from datetime import datetime, timedelta

from factory.retention.postgres import prune_postgres


def _seed(conn, now: datetime) -> None:
    conn.executescript(
        """
        CREATE TABLE runs (
            id TEXT PRIMARY KEY,
            started_at TEXT,
            completed_at TEXT
        );
        CREATE TABLE run_steps (
            id TEXT PRIMARY KEY,
            run_id TEXT,
            started_at TEXT
        );
        CREATE TABLE run_output_chunks (
            id INTEGER PRIMARY KEY,
            run_id TEXT,
            created_at TEXT
        );
        CREATE TABLE attention_items (id TEXT PRIMARY KEY, created_at TEXT);
        CREATE TABLE webhook_events (id TEXT PRIMARY KEY, received_at TEXT);
        CREATE TABLE quality_snapshots (id TEXT PRIMARY KEY, created_at TEXT);
        CREATE TABLE run_inline_sources (id TEXT PRIMARY KEY, created_at TEXT);
        """
    )
    old = (now - timedelta(days=60)).isoformat()
    fresh = (now - timedelta(days=1)).isoformat()

    # runs: one old+complete, one old+in-flight (must NOT be pruned), one fresh
    conn.executemany(
        "INSERT INTO runs VALUES (?,?,?)",
        [("r-old", old, old), ("r-flight", old, None), ("r-fresh", fresh, fresh)],
    )
    conn.executemany(
        "INSERT INTO run_steps VALUES (?,?,?)",
        [("s1", "r-old", old), ("s2", "r-flight", old), ("s3", "r-fresh", fresh)],
    )
    conn.executemany(
        "INSERT INTO run_output_chunks VALUES (?,?,?)",
        [(1, "r-old", old), (2, "r-flight", old), (3, "r-fresh", fresh)],
    )
    conn.executemany(
        "INSERT INTO attention_items VALUES (?,?)",
        [("a-old", old), ("a-fresh", fresh)],
    )
    conn.executemany(
        "INSERT INTO webhook_events VALUES (?,?)",
        [("w-old", old), ("w-fresh", fresh)],
    )
    conn.executemany(
        "INSERT INTO quality_snapshots VALUES (?,?)",
        [("q-old", old), ("q-fresh", fresh)],
    )
    conn.executemany(
        "INSERT INTO run_inline_sources VALUES (?,?)",
        [("i-old", old), ("i-fresh", fresh)],
    )
    conn.commit()


class _Adapter:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
    def execute(self, sql: str, params: tuple):
        return self.conn.execute(sql, params)
    def commit(self) -> None:
        self.conn.commit()


def test_prune_removes_old_completed_runs_and_dependents():
    now = datetime.utcnow()
    conn = sqlite3.connect(":memory:")
    _seed(conn, now)

    prune_postgres(connection=_Adapter(conn), days=30, now=now)

    # Old completed run + its dependents gone
    assert conn.execute("SELECT COUNT(*) FROM runs WHERE id='r-old'").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM run_steps WHERE run_id='r-old'").fetchone()[0] == 0
    # In-flight run preserved regardless of age
    assert conn.execute("SELECT COUNT(*) FROM runs WHERE id='r-flight'").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM run_steps WHERE run_id='r-flight'").fetchone()[0] == 1
    # Fresh rows preserved
    assert conn.execute("SELECT COUNT(*) FROM runs WHERE id='r-fresh'").fetchone()[0] == 1


def test_prune_removes_old_aux_rows():
    now = datetime.utcnow()
    conn = sqlite3.connect(":memory:")
    _seed(conn, now)

    prune_postgres(connection=_Adapter(conn), days=30, now=now)

    assert conn.execute("SELECT id FROM attention_items").fetchall() == [("a-fresh",)]
    assert conn.execute("SELECT id FROM webhook_events").fetchall() == [("w-fresh",)]
    assert conn.execute("SELECT id FROM quality_snapshots").fetchall() == [("q-fresh",)]
    assert conn.execute("SELECT id FROM run_inline_sources").fetchall() == [("i-fresh",)]
