import json

import asyncpg

from ..models import Memory, MemorySearchRequest


class PostgresMemoryRepository:
    """Stores memory metadata in Postgres. Qdrant holds vectors; this holds everything else."""

    # scope is the foreign-key category (immutable post-creation); only scope_id
    # may be reassigned through the update API.
    _UPDATABLE_COLUMNS = frozenset({"content", "memory_type", "scope_id", "confidence"})

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def save(self, memory: Memory) -> str:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO memories (
                    id, content, memory_type, scope, scope_id,
                    provenance, confidence, valid_from, valid_until,
                    version, created_at, updated_at, qdrant_id
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
                ON CONFLICT (id) DO UPDATE SET
                    content = EXCLUDED.content,
                    confidence = EXCLUDED.confidence,
                    updated_at = EXCLUDED.updated_at,
                    version = memories.version + 1
                """,
                memory.id,
                memory.content,
                memory.memory_type.value,
                memory.scope.value,
                memory.scope_id,
                json.dumps(memory.provenance),
                memory.confidence,
                memory.valid_from,
                memory.valid_until,
                memory.version,
                memory.created_at,
                memory.updated_at,
                memory.qdrant_id,
            )
        return memory.id

    async def get(self, id: str) -> Memory | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM memories WHERE id = $1", id)
        if not row:
            return None
        return _row_to_memory(row)

    async def search(self, request: MemorySearchRequest) -> list[Memory]:
        conditions = []
        params: list = []
        idx = 1

        if request.scope_id:
            conditions.append(f"scope_id = ${idx}")
            params.append(request.scope_id)
            idx += 1

        if request.memory_type:
            conditions.append(f"memory_type = ${idx}")
            params.append(request.memory_type.value)
            idx += 1

        if request.min_confidence > 0:
            conditions.append(f"confidence >= ${idx}")
            params.append(request.min_confidence)
            idx += 1

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        # Blank query = browse mode: newest first. Otherwise the caller re-ranks by relevance.
        order = "updated_at DESC" if not request.query.strip() else "confidence DESC"
        sql = f"SELECT * FROM memories {where} ORDER BY {order} LIMIT ${idx}"
        params.append(request.k)

        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
        return [_row_to_memory(r) for r in rows]

    async def update(self, id: str, updates: dict) -> None:
        if not updates:
            return
        for key in updates:
            if key not in self._UPDATABLE_COLUMNS:
                raise ValueError(f"unknown column: {key}")
        sets = ", ".join(f"{k} = ${i+2}" for i, k in enumerate(updates))
        values = list(updates.values())
        async with self._pool.acquire() as conn:
            await conn.execute(
                f"UPDATE memories SET {sets}, updated_at = now() WHERE id = $1",
                id, *values,
            )

    async def delete(self, id: str) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute("DELETE FROM memories WHERE id = $1", id)

    async def increment_access(self, id: str) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE memories SET access_count = access_count + 1, last_accessed_at = now() WHERE id = $1",
                id,
            )

    async def get_batch(self, ids: list[str]) -> dict[str, Memory]:
        if not ids:
            return {}
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM memories WHERE id = ANY($1::uuid[])",
                ids,
            )
        return {str(row["id"]): _row_to_memory(row) for row in rows}

    async def increment_access_batch(self, ids: list[str]) -> None:
        if not ids:
            return
        async with self._pool.acquire() as conn:
            await conn.execute(
                "UPDATE memories SET access_count = access_count + 1, last_accessed_at = now() WHERE id = ANY($1::uuid[])",
                ids,
            )

    async def get_graph_fact_access_batch(self, uuids: list[str]) -> dict[str, int]:
        if not uuids:
            return {}
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT fact_uuid, access_count FROM graph_fact_access WHERE fact_uuid = ANY($1::text[])",
                uuids,
            )
        return {row["fact_uuid"]: row["access_count"] for row in rows}

    async def increment_graph_fact_access_batch(self, uuids: list[str]) -> None:
        if not uuids:
            return
        async with self._pool.acquire() as conn:
            await conn.executemany(
                """
                INSERT INTO graph_fact_access (fact_uuid, access_count, last_accessed_at)
                VALUES ($1, 1, now())
                ON CONFLICT (fact_uuid)
                DO UPDATE SET access_count = graph_fact_access.access_count + 1,
                              last_accessed_at = now()
                """,
                [(uuid,) for uuid in uuids],
            )



def _row_to_memory(row: asyncpg.Record) -> Memory:
    from ..models import MemoryType, Scope
    return Memory(
        id=str(row["id"]),
        content=row["content"],
        memory_type=MemoryType(row["memory_type"]),
        scope=Scope(row["scope"]),
        scope_id=row["scope_id"],
        provenance=json.loads(row["provenance"]) if row["provenance"] else {},
        confidence=row["confidence"],
        valid_from=row["valid_from"],
        valid_until=row["valid_until"],
        version=row["version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        access_count=row["access_count"],
        last_accessed_at=row["last_accessed_at"],
        qdrant_id=str(row["qdrant_id"]) if row["qdrant_id"] else None,
    )
