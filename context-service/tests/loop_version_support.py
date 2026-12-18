"""A loop version for tests that need a pin to hang on.

Violation prevented: Silent Fallback. A test that skips when the database has no loop version passes
as "green" on a fresh CI database while asserting nothing; planting one makes the assertion always run.
"""
from __future__ import annotations


async def plant_loop_version(conn) -> None:
    loop_id = await conn.fetchval("INSERT INTO loops (name) VALUES ('test-pin-host-loop') RETURNING id")
    await conn.execute(
        "INSERT INTO loop_versions (loop_id, version, content_hash) VALUES ($1, 1, 'test-pin-host-version')", loop_id)
