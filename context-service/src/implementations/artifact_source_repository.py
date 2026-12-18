"""Postgres repository for Git-backed & external plugin artifact sources."""

from __future__ import annotations

import asyncpg

from ..models.artifact_models import ArtifactSource

_UPDATABLE_COLUMNS = frozenset({
    "kind", "repo_url", "branch", "path_prefix", "auth_mode", "auth_secret_ref", "enabled",
})


class ArtifactSourceRepository:
    """Persistence for artifact_sources rows."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def create(self, source: ArtifactSource) -> ArtifactSource:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO artifact_sources (
                    id, namespace, name, kind, repo_url, branch, path_prefix,
                    auth_mode, auth_secret_ref, enabled,
                    last_synced_at, last_commit_sha, last_sync_status, last_sync_error,
                    created_at, updated_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16)
                RETURNING *
                """,
                source.id, source.namespace, source.name, source.kind,
                source.repo_url, source.branch, source.path_prefix,
                source.auth_mode, source.auth_secret_ref, source.enabled,
                source.last_synced_at, source.last_commit_sha,
                source.last_sync_status, source.last_sync_error,
                source.created_at, source.updated_at,
            )
        return _row_to_source(row)

    async def get_by_name(self, name: str, namespace: str = "local") -> ArtifactSource | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM artifact_sources WHERE namespace = $1 AND name = $2",
                namespace, name,
            )
        return _row_to_source(row) if row else None

    async def list_all(
        self, *, namespace: str = "local", enabled: bool | None = None
    ) -> list[ArtifactSource]:
        clauses = ["namespace = $1"]
        params: list = [namespace]
        if enabled is not None:
            clauses.append("enabled = $2")
            params.append(enabled)
        where = " AND ".join(clauses)
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM artifact_sources WHERE {where} ORDER BY name", *params
            )
        return [_row_to_source(r) for r in rows]

    async def update(
        self, name: str, updates: dict, namespace: str = "local"
    ) -> ArtifactSource | None:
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
            params.append(value)
            idx += 1
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"UPDATE artifact_sources SET {', '.join(set_clauses)} "
                "WHERE namespace = $1 AND name = $2 RETURNING *",
                *params,
            )
        return _row_to_source(row) if row else None

    async def record_sync_result(
        self,
        name: str,
        *,
        status: str,
        commit_sha: str | None = None,
        error: str | None = None,
        namespace: str = "local",
    ) -> ArtifactSource | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE artifact_sources
                SET last_synced_at = now(),
                    last_commit_sha = COALESCE($3, last_commit_sha),
                    last_sync_status = $4,
                    last_sync_error = $5,
                    updated_at = now()
                WHERE namespace = $1 AND name = $2
                RETURNING *
                """,
                namespace, name, commit_sha, status, error,
            )
        return _row_to_source(row) if row else None

    async def delete(self, name: str, namespace: str = "local") -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM artifact_sources WHERE namespace = $1 AND name = $2",
                namespace, name,
            )
        return result != "DELETE 0"


def _row_to_source(row: asyncpg.Record) -> ArtifactSource:
    return ArtifactSource(
        id=str(row["id"]),
        namespace=row["namespace"],
        name=row["name"],
        kind=row["kind"],
        repo_url=row["repo_url"],
        branch=row["branch"],
        path_prefix=row["path_prefix"],
        auth_mode=row["auth_mode"],
        auth_secret_ref=row["auth_secret_ref"],
        enabled=row["enabled"],
        last_synced_at=row["last_synced_at"],
        last_commit_sha=row["last_commit_sha"],
        last_sync_status=row["last_sync_status"],
        last_sync_error=row["last_sync_error"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
