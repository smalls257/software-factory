from __future__ import annotations

import json

import asyncpg

from ..models import ToolDef


class ToolRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def create(self, tool: ToolDef) -> ToolDef:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO tools (id, name, description, server_id, permission_schema, input_schema, is_active, created_at, updated_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                """,
                tool.id, tool.name, tool.description,
                tool.server_id or None,
                json.dumps(tool.permission_schema),
                json.dumps(tool.input_schema) if tool.input_schema is not None else None,
                tool.is_active, tool.created_at, tool.updated_at,
            )
        return tool

    async def get_by_id(self, tool_id: str) -> ToolDef | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM tools WHERE id = $1::uuid", tool_id)
        return _row_to_tool(row) if row else None

    async def get_by_name(self, name: str, *, server_id: str | None = None) -> ToolDef | None:
        """First active tool with this name; pass `server_id` when two servers may share it."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM tools WHERE name = $1 AND is_active = TRUE "
                "AND ($2::uuid IS NULL OR server_id = $2::uuid) ORDER BY created_at LIMIT 1",
                name, server_id or None,
            )
        return _row_to_tool(row) if row else None

    async def list_all(self, *, is_active: bool | None = None, server_id: str | None = None) -> list[ToolDef]:
        clauses = []
        params: list = []
        i = 1
        if is_active is not None:
            clauses.append(f"is_active = ${i}")
            params.append(is_active)
            i += 1
        if server_id is not None:
            clauses.append(f"server_id = ${i}::uuid")
            params.append(server_id)
            i += 1
        where = " AND ".join(clauses) if clauses else "TRUE"
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM tools WHERE {where} ORDER BY name", *params
            )
        return [_row_to_tool(r) for r in rows]

    async def update(self, tool_id: str, updates: dict) -> ToolDef | None:
        """Update one tool by id; `is_active` is writable so rediscovery can revive a tool."""
        set_clauses, params = _set_clauses(updates)
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"UPDATE tools SET {', '.join(set_clauses)} WHERE id = $1::uuid RETURNING *",
                tool_id, *params,
            )
        return _row_to_tool(row) if row else None

    async def deactivate(self, tool_id: str) -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                "UPDATE tools SET is_active = FALSE, updated_at = now() WHERE id = $1::uuid AND is_active = TRUE",
                tool_id,
            )
        return result != "UPDATE 0"


_UPDATABLE = ("description", "permission_schema", "input_schema", "is_active")
_JSON_COLUMNS = frozenset({"permission_schema", "input_schema"})


def _set_clauses(updates: dict) -> tuple[list[str], list]:
    clauses, params = ["updated_at = now()"], []
    for key in _UPDATABLE:
        if key not in updates:
            continue
        value = updates[key]
        params.append(json.dumps(value) if key in _JSON_COLUMNS and value is not None else value)
        clauses.append(f"{key} = ${len(params) + 1}")
    return clauses, params


def _row_to_tool(row: asyncpg.Record) -> ToolDef:
    permission_schema = row["permission_schema"]
    if isinstance(permission_schema, str):
        permission_schema = json.loads(permission_schema)

    input_schema = row.get("input_schema")
    if isinstance(input_schema, str):
        input_schema = json.loads(input_schema)

    return ToolDef(
        id=str(row["id"]),
        name=row["name"],
        description=row["description"],
        server_id=str(row["server_id"]) if row.get("server_id") else "",
        input_schema=input_schema,
        permission_schema=permission_schema,
        is_active=row["is_active"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
