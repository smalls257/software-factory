from __future__ import annotations

import json

import asyncpg

from ..models import CatalogNode, CatalogNodeVersion, GatePolicy, NodeType, SecretReq


class CatalogNodeRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def create(self, node: CatalogNode) -> CatalogNode:
        secrets_json = json.dumps([s.model_dump() for s in node.required_secrets])
        policy_val = node.gate_policy.value if node.gate_policy else None
        async with self._pool.acquire() as conn:
            existing = await conn.fetchrow("SELECT id, version, is_active FROM catalog_nodes WHERE name = $1", node.name)
            if existing and not existing["is_active"]:
                revived = node.model_copy(update={"id": str(existing["id"]), "version": int(existing["version"]) + 1, "is_active": True})
                await conn.execute(
                    """
                    UPDATE catalog_nodes
                       SET version=$2, description=$3, tags=$4, author=$5, node_type=$6,
                           function_ref=$7, reads=$8, writes=$9, operation_summary=$10,
                           source_code=$11, required_secrets=$12, gate_policy=$13, runtime=$14,
                           is_active=TRUE, updated_at=now()
                     WHERE id=$1
                    """,
                    existing["id"], revived.version, revived.description, revived.tags, revived.author,
                    revived.node_type.value, revived.function_ref, revived.reads, revived.writes,
                    revived.operation_summary, revived.source_code, secrets_json, policy_val, revived.runtime,
                )
                await self._write_version(conn, revived, "Reactivated version")
                return revived
            await conn.execute(
                """
                INSERT INTO catalog_nodes
                    (id, name, version, description, tags, author, node_type,
                     function_ref, reads, writes,
                     operation_summary, source_code,
                     required_secrets, gate_policy, runtime, is_active, created_at, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18)
                """,
                node.id, node.name, node.version, node.description,
                node.tags, node.author, node.node_type.value,
                node.function_ref, node.reads, node.writes,
                node.operation_summary, node.source_code,
                secrets_json, policy_val, node.runtime,
                node.is_active, node.created_at, node.updated_at,
            )
            await self._write_version(conn, node, "Initial version")
        return node

    async def get_by_name(self, name: str) -> CatalogNode | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM catalog_nodes WHERE name = $1 AND is_active = TRUE", name
            )
        return _row_to_node(row) if row else None

    async def list_all(
        self,
        *,
        node_type: str | None = None,
        tags: list[str] | None = None,
    ) -> list[CatalogNode]:
        clauses = ["is_active = TRUE"]
        params: list = []
        i = 1
        if node_type:
            clauses.append(f"node_type = ${i}")
            params.append(node_type)
            i += 1
        if tags:
            clauses.append(f"tags @> ${i}")
            params.append(tags)
            i += 1
        where = " AND ".join(clauses)
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(f"SELECT * FROM catalog_nodes WHERE {where} ORDER BY name", *params)
        return [_row_to_node(r) for r in rows]

    async def update(self, name: str, updates: dict, change_summary: str = "") -> CatalogNode | None:
        node = await self.get_by_name(name)
        if not node:
            return None
        new_version = node.version + 1
        set_clauses = []
        params: list = [name]
        i = 2
        allowed = {"description", "tags", "function_ref", "reads", "writes", "operation_summary", "source_code", "runtime"}
        for key, value in updates.items():
            if key == "required_secrets":
                set_clauses.append(f"required_secrets = ${i}")
                dumped = [rs if isinstance(rs, dict) else rs.model_dump() for rs in value]
                params.append(json.dumps(dumped))
                i += 1
            elif key == "gate_policy":
                set_clauses.append(f"gate_policy = ${i}")
                params.append(value.value if isinstance(value, GatePolicy) else value)
                i += 1
            elif key in allowed:
                set_clauses.append(f"{key} = ${i}")
                params.append(value)
                i += 1
        set_clauses.append(f"version = ${i}")
        params.append(new_version)
        i += 1
        set_clauses.append("updated_at = now()")
        async with self._pool.acquire() as conn:
            await conn.execute(
                f"UPDATE catalog_nodes SET {', '.join(set_clauses)} WHERE name = $1",
                *params,
            )
            updated = await conn.fetchrow("SELECT * FROM catalog_nodes WHERE name = $1", name)
            updated_node = _row_to_node(updated)
            await self._write_version(conn, updated_node, change_summary)
        return updated_node

    async def deactivate(self, name: str) -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                "UPDATE catalog_nodes SET is_active = FALSE, updated_at = now() WHERE name = $1 AND is_active = TRUE",
                name,
            )
        return result != "UPDATE 0"

    async def list_versions(self, name: str) -> list[CatalogNodeVersion]:
        async with self._pool.acquire() as conn:
            node_row = await conn.fetchrow("SELECT id FROM catalog_nodes WHERE name = $1", name)
            if not node_row:
                return []
            rows = await conn.fetch(
                "SELECT * FROM catalog_node_versions WHERE catalog_node_id = $1 ORDER BY version DESC",
                node_row["id"],
            )
        return [_row_to_version(r) for r in rows]

    async def _write_version(
        self, conn: asyncpg.Connection, node: CatalogNode, change_summary: str
    ) -> None:
        await conn.execute(
            """
            INSERT INTO catalog_node_versions
                (catalog_node_id, version, config_snapshot, change_summary, created_by)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (catalog_node_id, version) DO NOTHING
            """,
            node.id, node.version,
            json.dumps(node.model_dump(mode="json")),
            change_summary, node.author,
        )


def _row_to_node(row: asyncpg.Record) -> CatalogNode:
    required_secrets_raw = row.get("required_secrets", [])
    if isinstance(required_secrets_raw, str):
        required_secrets_raw = json.loads(required_secrets_raw)
    return CatalogNode(
        id=str(row["id"]),
        name=row["name"],
        version=row["version"],
        description=row["description"],
        tags=list(row["tags"]),
        author=row["author"],
        node_type=NodeType(row["node_type"]),
        function_ref=row["function_ref"],
        reads=list(row["reads"]),
        writes=list(row["writes"]),
        operation_summary=row.get("operation_summary", ""),
        source_code=row.get("source_code"),
        runtime=row.get("runtime"),
        required_secrets=[SecretReq(**d) for d in required_secrets_raw],
        gate_policy=GatePolicy(row["gate_policy"]) if row["gate_policy"] else None,
        is_active=row["is_active"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_version(row: asyncpg.Record) -> CatalogNodeVersion:
    snapshot = row["config_snapshot"]
    if isinstance(snapshot, str):
        snapshot = json.loads(snapshot)
    return CatalogNodeVersion(
        catalog_node_id=str(row["catalog_node_id"]),
        version=row["version"],
        config_snapshot=snapshot,
        change_summary=row["change_summary"],
        created_at=row["created_at"],
        created_by=row["created_by"],
    )
