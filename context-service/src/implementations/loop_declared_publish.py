"""Writing a loop_versions row, at a declared version or the next free one.

A source that declares `version: N` must mean the same thing on every
install, so the number is honored instead of being minted from MAX()+1.
"""
import asyncpg

# Concurrent publishes of *different* content can both compute the same
# MAX(version)+1 and race on the (loop_id, version) constraint; that is a
# retryable ordering collision, not a correctness bug, so a small bounded
# retry resolves it rather than surfacing a transient error to the caller.
MAX_PUBLISH_ATTEMPTS = 5


class LoopVersionConflict(Exception):
    """A declared version disagrees with what the registry already holds.

    Versions are immutable: changing content means declaring a new version,
    never rewriting or renumbering an old one.
    """


async def publish_loop_row(conn: asyncpg.Connection, loop_id, definition: dict, content_hash: str, encode):
    """Publish at `definition["version"]` when it is an int, else MAX()+1."""
    declared = definition.get("version")
    if isinstance(declared, int) and not isinstance(declared, bool):
        return await _publish_declared(conn, loop_id, declared, definition, content_hash, encode)
    return await _publish_next(conn, loop_id, definition, content_hash, encode)


async def _publish_declared(conn, loop_id, declared: int, definition: dict, content_hash: str, encode):
    for _ in range(MAX_PUBLISH_ATTEMPTS):
        existing = await _existing_row_or_none(conn, loop_id, declared, content_hash)
        if existing is not None:
            return existing
        try:
            async with conn.transaction():
                return await _insert_row(conn, loop_id, declared, definition, content_hash, encode)
        except asyncpg.UniqueViolationError:
            continue  # another publisher won the race; re-read and judge what it wrote
    raise RuntimeError(f"could not publish loop {loop_id} at version {declared} after {MAX_PUBLISH_ATTEMPTS} attempts")


async def _existing_row_or_none(conn, loop_id, declared: int, content_hash: str):
    """The row to return for an idempotent republish, None when the slot is free.
    Raises LoopVersionConflict when the version or the content is taken."""
    same_content = await conn.fetchrow(
        "SELECT * FROM loop_versions WHERE loop_id = $1 AND content_hash = $2", loop_id, content_hash
    )
    if same_content is not None:
        return _accept_same_content(same_content, declared)
    at_version = await conn.fetchval(
        "SELECT 1 FROM loop_versions WHERE loop_id = $1 AND version = $2", loop_id, declared
    )
    if at_version:
        raise LoopVersionConflict(
            f"version {declared} already exists with different content; publish changed content as a new version"
        )
    return None


def _accept_same_content(row, declared: int):
    if row["version"] != declared:
        raise LoopVersionConflict(
            f"identical content already exists as version {row['version']}; refusing to republish it as version {declared}"
        )
    return row


async def _publish_next(conn, loop_id, definition: dict, content_hash: str, encode):
    """Insert the next version, retrying on a lost race for the version
    number. A lost race on content_hash is not retried — it means another
    connection already published this exact content, so that row is the
    answer."""
    for _ in range(MAX_PUBLISH_ATTEMPTS):
        try:
            async with conn.transaction():
                next_version = await conn.fetchval(
                    "SELECT COALESCE(MAX(version), 0) + 1 FROM loop_versions WHERE loop_id = $1", loop_id
                )
                row = await _insert_row(conn, loop_id, next_version, definition, content_hash, encode)
        except asyncpg.UniqueViolationError:
            continue  # lost the (loop_id, version) race — retry with a fresh MAX()
        if row is not None:
            return row
        return await conn.fetchrow(
            "SELECT * FROM loop_versions WHERE loop_id = $1 AND content_hash = $2", loop_id, content_hash
        )
    raise RuntimeError(f"could not publish loop version for loop {loop_id} after {MAX_PUBLISH_ATTEMPTS} attempts")


async def _insert_row(conn, loop_id, version: int, definition: dict, content_hash: str, encode):
    """None (not a row) when ON CONFLICT (loop_id, content_hash) suppressed
    the insert, i.e. identical content already exists."""
    return await conn.fetchrow(
        """
        INSERT INTO loop_versions (
            loop_id, version, graph, params, outputs, repeat_config, content_hash, author
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
        ON CONFLICT (loop_id, content_hash) DO NOTHING
        RETURNING *
        """,
        loop_id, version,
        encode(definition.get("graph")), encode(definition.get("params")),
        encode(definition.get("outputs")), encode(definition.get("repeat_config")),
        content_hash, definition.get("author"),
    )
