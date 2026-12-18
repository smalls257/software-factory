"""Postgres repository for Plugins."""

from __future__ import annotations

import json

import asyncpg

from ..models.artifact_models import Plugin

_UPDATABLE_COLUMNS = frozenset({"version", "kind", "description", "manifest", "source_url", "enabled"})


class PluginRepository:
    """Persistence for plugins rows."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def create(self, plugin: Plugin) -> Plugin:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO plugins (
                    id, namespace, name, version, kind, description, manifest,
                    source_url, source_id, source_path, source_commit_sha,
                    enabled, created_at, updated_at, files
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
                RETURNING *
                """,
                plugin.id, plugin.namespace, plugin.name, plugin.version,
                plugin.kind, plugin.description, json.dumps(plugin.manifest),
                plugin.source_url, plugin.source_id, plugin.source_path,
                plugin.source_commit_sha, plugin.enabled,
                plugin.created_at, plugin.updated_at,
                json.dumps(plugin.files),
            )
        return _row_to_plugin(row)

    async def upsert_from_source(self, plugin: Plugin) -> Plugin:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO plugins (
                    id, namespace, name, version, kind, description, manifest,
                    source_url, source_id, source_path, source_commit_sha,
                    enabled, created_at, updated_at, files
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
                ON CONFLICT (namespace, name) DO UPDATE SET
                    version = EXCLUDED.version,
                    kind = EXCLUDED.kind,
                    description = EXCLUDED.description,
                    manifest = EXCLUDED.manifest,
                    files = EXCLUDED.files,
                    source_url = EXCLUDED.source_url,
                    source_id = EXCLUDED.source_id,
                    source_path = EXCLUDED.source_path,
                    source_commit_sha = EXCLUDED.source_commit_sha,
                    enabled = TRUE,
                    updated_at = now()
                RETURNING *
                """,
                plugin.id, plugin.namespace, plugin.name, plugin.version,
                plugin.kind, plugin.description, json.dumps(plugin.manifest),
                plugin.source_url, plugin.source_id, plugin.source_path,
                plugin.source_commit_sha, plugin.enabled,
                plugin.created_at, plugin.updated_at,
                json.dumps(plugin.files),
            )
        return _row_to_plugin(row)

    async def get_by_name(self, name: str, namespace: str = "local") -> Plugin | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM plugins WHERE namespace = $1 AND name = $2",
                namespace, name,
            )
        return _row_to_plugin(row) if row else None

    async def list_all(
        self,
        *,
        namespace: str = "local",
        enabled: bool | None = None,
        kind: str | None = None,
        source_id: str | None = None,
    ) -> list[Plugin]:
        clauses = ["namespace = $1"]
        params: list = [namespace]
        idx = 2
        if enabled is not None:
            clauses.append(f"enabled = ${idx}")
            params.append(enabled)
            idx += 1
        if kind is not None:
            clauses.append(f"kind = ${idx}")
            params.append(kind)
            idx += 1
        if source_id is not None:
            clauses.append(f"source_id = ${idx}::uuid")
            params.append(source_id)
            idx += 1
        where = " AND ".join(clauses)
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM plugins WHERE {where} ORDER BY name", *params
            )
        return [_row_to_plugin(r) for r in rows]

    async def update(
        self, name: str, updates: dict, namespace: str = "local"
    ) -> Plugin | None:
        existing = await self.get_by_name(name, namespace=namespace)
        if not existing:
            return None
        set_clauses = ["updated_at = now()"]
        params: list = [namespace, name]
        idx = 3
        for key, value in updates.items():
            if key not in _UPDATABLE_COLUMNS:
                continue
            set_clauses.append(f"{key} = ${idx}")
            params.append(json.dumps(value) if key == "manifest" else value)
            idx += 1
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"UPDATE plugins SET {', '.join(set_clauses)} "
                "WHERE namespace = $1 AND name = $2 RETURNING *",
                *params,
            )
        return _row_to_plugin(row) if row else None

    async def toggle(self, name: str, namespace: str = "local") -> Plugin | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE plugins SET enabled = NOT enabled, updated_at = now()
                WHERE namespace = $1 AND name = $2
                RETURNING *
                """,
                namespace, name,
            )
        return _row_to_plugin(row) if row else None

    async def delete(self, name: str, namespace: str = "local") -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM plugins WHERE namespace = $1 AND name = $2",
                namespace, name,
            )
        return result != "DELETE 0"


def _row_to_plugin(row: asyncpg.Record) -> Plugin:
    manifest = row["manifest"]
    if isinstance(manifest, str):
        manifest = json.loads(manifest)
    return Plugin(
        id=str(row["id"]),
        namespace=row["namespace"],
        name=row["name"],
        version=row["version"],
        kind=row["kind"],
        description=row["description"],
        manifest=manifest,
        files=json.loads(row["files"]) if isinstance(row["files"], str) else (row["files"] or []),
        source_url=row["source_url"],
        source_id=str(row["source_id"]) if row.get("source_id") else None,
        source_path=row["source_path"],
        source_commit_sha=row["source_commit_sha"],
        enabled=row["enabled"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
