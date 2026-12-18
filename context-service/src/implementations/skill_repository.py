"""Postgres repository for Skills."""

from __future__ import annotations

import json

import asyncpg

from ..models.artifact_models import Skill

_JSONB_COLUMNS = frozenset({"tools", "tags", "files"})
_UPDATABLE_COLUMNS = frozenset({"description", "instructions", "tools", "tags", "files", "is_active"})


class SkillRepository:
    """Persistence for skills rows."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def create(self, skill: Skill) -> Skill:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO skills (
                    id, namespace, name, version, description, instructions,
                    tools, tags, source_id, source_path, source_commit_sha,
                    is_active, created_at, updated_at, files
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
                RETURNING *
                """,
                skill.id, skill.namespace, skill.name, skill.version,
                skill.description, skill.instructions,
                json.dumps(skill.tools), json.dumps(skill.tags),
                skill.source_id, skill.source_path, skill.source_commit_sha,
                skill.is_active, skill.created_at, skill.updated_at,
                json.dumps(skill.files),
            )
        return _row_to_skill(row)

    async def upsert_from_source(self, skill: Skill) -> Skill:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO skills (
                    id, namespace, name, version, description, instructions,
                    tools, tags, source_id, source_path, source_commit_sha,
                    is_active, created_at, updated_at, files
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
                ON CONFLICT (namespace, name) DO UPDATE SET
                    version = EXCLUDED.version,
                    description = EXCLUDED.description,
                    instructions = EXCLUDED.instructions,
                    tools = EXCLUDED.tools,
                    files = EXCLUDED.files,
                    tags = EXCLUDED.tags,
                    source_id = EXCLUDED.source_id,
                    source_path = EXCLUDED.source_path,
                    source_commit_sha = EXCLUDED.source_commit_sha,
                    is_active = TRUE,
                    updated_at = now()
                RETURNING *
                """,
                skill.id, skill.namespace, skill.name, skill.version,
                skill.description, skill.instructions,
                json.dumps(skill.tools), json.dumps(skill.tags),
                skill.source_id, skill.source_path, skill.source_commit_sha,
                skill.is_active, skill.created_at, skill.updated_at,
                json.dumps(skill.files),
            )
        return _row_to_skill(row)

    async def get_by_name(self, name: str, namespace: str = "local") -> Skill | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM skills WHERE namespace = $1 AND name = $2",
                namespace, name,
            )
        return _row_to_skill(row) if row else None

    async def list_all(
        self,
        *,
        namespace: str = "local",
        is_active: bool | None = None,
        source_id: str | None = None,
    ) -> list[Skill]:
        clauses = ["namespace = $1"]
        params: list = [namespace]
        idx = 2
        if is_active is not None:
            clauses.append(f"is_active = ${idx}")
            params.append(is_active)
            idx += 1
        if source_id is not None:
            clauses.append(f"source_id = ${idx}::uuid")
            params.append(source_id)
            idx += 1
        where = " AND ".join(clauses)
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM skills WHERE {where} ORDER BY name", *params
            )
        return [_row_to_skill(r) for r in rows]

    async def update(
        self, name: str, updates: dict, namespace: str = "local"
    ) -> Skill | None:
        existing = await self.get_by_name(name, namespace=namespace)
        if not existing:
            return None
        set_clauses = ["version = version + 1", "updated_at = now()"]
        params: list = [namespace, name]
        idx = 3
        for key, value in updates.items():
            if key not in _UPDATABLE_COLUMNS:
                continue
            set_clauses.append(f"{key} = ${idx}")
            params.append(json.dumps(value) if key in _JSONB_COLUMNS else value)
            idx += 1
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"UPDATE skills SET {', '.join(set_clauses)} "
                "WHERE namespace = $1 AND name = $2 RETURNING *",
                *params,
            )
        return _row_to_skill(row) if row else None

    async def delete(self, name: str, namespace: str = "local") -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM skills WHERE namespace = $1 AND name = $2",
                namespace, name,
            )
        return result != "DELETE 0"


def _decode_json(value):
    return json.loads(value) if isinstance(value, str) else value


def _row_to_skill(row: asyncpg.Record) -> Skill:
    return Skill(
        id=str(row["id"]),
        namespace=row["namespace"],
        name=row["name"],
        version=row["version"],
        description=row["description"],
        instructions=row["instructions"],
        tools=_decode_json(row["tools"]),
        files=_decode_json(row["files"]) or [],
        tags=_decode_json(row["tags"]),
        source_id=str(row["source_id"]) if row.get("source_id") else None,
        source_path=row["source_path"],
        source_commit_sha=row["source_commit_sha"],
        is_active=row["is_active"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
