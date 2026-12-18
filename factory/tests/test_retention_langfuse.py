"""Langfuse pruner deletes traces older than N days from the Langfuse Postgres
DB directly. (Langfuse does not ship a public delete-by-age API at this time.)"""
import sqlite3
from datetime import datetime, timedelta

from factory.retention.langfuse import prune_langfuse_traces


def test_prune_deletes_old_traces():
    now = datetime.utcnow()
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE traces (id TEXT PRIMARY KEY, created_at TEXT);
        CREATE TABLE observations (id TEXT PRIMARY KEY, trace_id TEXT, created_at TEXT);
        """
    )
    old_ts = (now - timedelta(days=45)).isoformat()
    fresh_ts = (now - timedelta(days=1)).isoformat()
    conn.executemany("INSERT INTO traces VALUES (?,?)",
                     [("t-old", old_ts), ("t-fresh", fresh_ts)])
    conn.executemany("INSERT INTO observations VALUES (?,?,?)",
                     [("o1", "t-old", old_ts), ("o2", "t-fresh", fresh_ts)])
    conn.commit()

    class _Adapter:
        def execute(self, sql, params):
            return conn.execute(sql, params)
        def commit(self):
            conn.commit()

    deleted = prune_langfuse_traces(connection=_Adapter(), days=30, now=now)
    assert deleted >= 2  # one trace + its observations

    remaining_traces = conn.execute("SELECT id FROM traces").fetchall()
    assert remaining_traces == [("t-fresh",)]
    remaining_obs = conn.execute("SELECT id FROM observations").fetchall()
    assert remaining_obs == [("o2",)]
