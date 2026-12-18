from __future__ import annotations

import json

import asyncpg

from ..models import McpServer, McpTransport


class McpServerRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def create(self, server: McpServer) -> McpServer:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO mcp_servers
                    (id, name, description, transport, command, args, env_vars,
                     url, headers, is_system, default_permissions, is_active,
                     created_at, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
                """,
                server.id, server.name, server.description, server.transport.value,
                server.command, json.dumps(server.args), json.dumps(server.env_vars),
                server.url, json.dumps(server.headers),
                server.is_system, json.dumps(server.default_permissions),
                server.is_active, server.created_at, server.updated_at,
            )
        return server

    async def get_by_name(self, name: str) -> McpServer | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM mcp_servers WHERE name = $1", name
            )
        return _row_to_server(row) if row else None

    async def list_all(self, *, is_active: bool | None = None) -> list[McpServer]:
        clauses = []
        params: list = []
        i = 1
        if is_active is not None:
            clauses.append(f"is_active = ${i}")
            params.append(is_active)
            i += 1
        where = " AND ".join(clauses) if clauses else "TRUE"
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM mcp_servers WHERE {where} ORDER BY name", *params
            )
        return [_row_to_server(r) for r in rows]

    async def update(self, name: str, updates: dict) -> McpServer | None:
        server = await self.get_by_name(name)
        if not server:
            return None
        allowed = {"description", "transport", "command", "args", "env_vars", "url", "headers", "default_permissions"}
        set_clauses = ["updated_at = now()"]
        params: list = [name]
        i = 2
        for key, value in updates.items():
            if key not in allowed:
                continue
            if key == "transport":
                set_clauses.append(f"{key} = ${i}")
                params.append(McpTransport(value).value)
            elif key in {"args", "env_vars", "headers", "default_permissions"}:
                set_clauses.append(f"{key} = ${i}")
                params.append(json.dumps(value))
            else:
                set_clauses.append(f"{key} = ${i}")
                params.append(value)
            i += 1
        async with self._pool.acquire() as conn:
            await conn.execute(
                f"UPDATE mcp_servers SET {', '.join(set_clauses)} WHERE name = $1", *params
            )
            row = await conn.fetchrow("SELECT * FROM mcp_servers WHERE name = $1", name)
        return _row_to_server(row) if row else None

    async def delete(self, name: str) -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM mcp_servers WHERE name = $1", name
            )
        return result != "DELETE 0"


def _row_to_server(row: asyncpg.Record) -> McpServer:
    args = row["args"]
    if isinstance(args, str):
        args = json.loads(args)
    env_vars = row["env_vars"]
    if isinstance(env_vars, str):
        env_vars = json.loads(env_vars)
    headers = row["headers"]
    if isinstance(headers, str):
        headers = json.loads(headers)
    default_permissions = row["default_permissions"]
    if isinstance(default_permissions, str):
        default_permissions = json.loads(default_permissions)

    return McpServer(
        id=str(row["id"]),
        name=row["name"],
        description=row["description"],
        transport=McpTransport(row["transport"]),
        command=row["command"],
        args=args,
        env_vars=env_vars,
        url=row["url"],
        headers=headers,
        is_system=row["is_system"],
        default_permissions=default_permissions,
        is_active=row["is_active"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
