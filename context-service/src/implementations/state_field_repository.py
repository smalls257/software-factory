from __future__ import annotations

import json

import asyncpg

from ..models import FieldType, StateFieldDef


class StateFieldRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def create(self, field: StateFieldDef) -> StateFieldDef:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO state_fields
                    (id, name, field_type, description, constraints, default_value, is_active, created_at, updated_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                """,
                field.id, field.name, field.field_type.value,
                field.description, json.dumps(field.constraints),
                json.dumps(field.default_value),
                field.is_active, field.created_at, field.updated_at,
            )
        return field

    async def get_by_name(self, name: str) -> StateFieldDef | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM state_fields WHERE name = $1 AND is_active = TRUE", name
            )
        return _row_to_field(row) if row else None

    async def list_all(
        self, *, field_type: str | None = None, is_active: bool | None = None
    ) -> list[StateFieldDef]:
        clauses = []
        params: list = []
        i = 1
        if field_type:
            clauses.append(f"field_type = ${i}")
            params.append(field_type)
            i += 1
        if is_active is not None:
            clauses.append(f"is_active = ${i}")
            params.append(is_active)
            i += 1
        where = " AND ".join(clauses) if clauses else "TRUE"
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM state_fields WHERE {where} ORDER BY name", *params
            )
        return [_row_to_field(r) for r in rows]

    async def update(self, name: str, updates: dict) -> StateFieldDef | None:
        field = await self.get_by_name(name)
        if not field:
            return None
        allowed = {"description", "constraints", "default_value"}
        set_clauses = ["updated_at = now()"]
        params: list = [name]
        i = 2
        for key, value in updates.items():
            if key not in allowed:
                continue
            if key in ("constraints", "default_value"):
                set_clauses.append(f"{key} = ${i}")
                params.append(json.dumps(value))
            else:
                set_clauses.append(f"{key} = ${i}")
                params.append(value)
            i += 1
        async with self._pool.acquire() as conn:
            await conn.execute(
                f"UPDATE state_fields SET {', '.join(set_clauses)} WHERE name = $1",
                *params,
            )
            row = await conn.fetchrow("SELECT * FROM state_fields WHERE name = $1", name)
        return _row_to_field(row) if row else None

    async def deactivate(self, name: str) -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                "UPDATE state_fields SET is_active = FALSE, updated_at = now() WHERE name = $1 AND is_active = TRUE",
                name,
            )
        return result != "UPDATE 0"


def _row_to_field(row: asyncpg.Record) -> StateFieldDef:
    constraints = row["constraints"]
    if isinstance(constraints, str):
        constraints = json.loads(constraints)
    default_value = row["default_value"]
    if isinstance(default_value, str):
        default_value = json.loads(default_value)
    return StateFieldDef(
        id=str(row["id"]),
        name=row["name"],
        field_type=FieldType(row["field_type"]),
        description=row["description"],
        constraints=constraints,
        default_value=default_value,
        is_active=row["is_active"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
