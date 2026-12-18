"""Publish one action manifest to catalog_nodes at the version it declares.

Exists so a catalog version number is a fact written in source, not a count of
how many times a database was edited. Same version with different content is
refused loudly (conflict): overwriting it would hide an unbumped version.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

import asyncpg

from ..models import CatalogNode

logger = logging.getLogger(__name__)

PLATFORM_AUTHOR = "platform"
_CONTENT_KEYS = (
    "description", "node_type", "function_ref", "reads", "writes", "tags",
    "gate_policy", "required_secrets", "operation_summary",
)


async def publish_declared_action(pool: asyncpg.Pool, manifest: dict) -> str:
    async with pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            "SELECT * FROM catalog_nodes WHERE name = $1 FOR UPDATE", manifest["name"]
        )
        if row is None:
            await _insert_row(conn, manifest)
            return "created"
        return await _reconcile_row(conn, row, manifest)


async def _reconcile_row(conn: asyncpg.Connection, row: asyncpg.Record, manifest: dict) -> str:
    declared, stored = manifest["version"], row["version"]
    if stored > declared:
        logger.warning("Action '%s' is ahead: row v%s, manifest v%s", manifest["name"], stored, declared)
        return "ahead"
    if stored == declared:
        return _compare_at_same_version(row, manifest)
    await _update_row(conn, row, manifest)
    return "updated"


def _compare_at_same_version(row: asyncpg.Record, manifest: dict) -> str:
    if _row_content_hash(row) == _manifest_content_hash(manifest):
        return "unchanged"
    logger.error(
        "Action '%s' conflict: v%s in the database differs from the manifest at the same version; "
        "bump the manifest version", manifest["name"], manifest["version"],
    )
    return "conflict"


async def _insert_row(conn: asyncpg.Connection, manifest: dict) -> None:
    node = _node_from_manifest(manifest)
    await conn.execute(
        """
        INSERT INTO catalog_nodes
            (id, name, version, description, tags, author, node_type, function_ref,
             reads, writes, operation_summary, source_code, required_secrets,
             gate_policy, is_active, created_at, updated_at)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,NULL,$12,$13,TRUE,$14,$14)
        """,
        node.id, node.name, node.version, node.description, node.tags, node.author,
        node.node_type.value, node.function_ref, node.reads, node.writes,
        node.operation_summary, json.dumps(manifest["required_secrets"]),
        manifest["gate_policy"], node.created_at,
    )
    await _write_snapshot(conn, node, "Initial version")


async def _update_row(conn: asyncpg.Connection, row: asyncpg.Record, manifest: dict) -> None:
    # is_active is left alone: an operator who turned an action off must not find it back on after an upgrade.
    node = _node_from_manifest(manifest).model_copy(update={"id": str(row["id"]), "is_active": row["is_active"]})
    await conn.execute(
        """
        UPDATE catalog_nodes
           SET version=$2, description=$3, tags=$4, author=$5, node_type=$6, function_ref=$7,
               reads=$8, writes=$9, operation_summary=$10, required_secrets=$11,
               gate_policy=$12, source_code=NULL, updated_at=now()
         WHERE id=$1
        """,
        row["id"], node.version, node.description, node.tags, node.author,
        node.node_type.value, node.function_ref, node.reads, node.writes,
        node.operation_summary, json.dumps(manifest["required_secrets"]), manifest["gate_policy"],
    )
    await _write_snapshot(conn, node, f"Declared version {node.version}")


async def _write_snapshot(conn: asyncpg.Connection, node: CatalogNode, change_summary: str) -> None:
    await conn.execute(
        """
        INSERT INTO catalog_node_versions
            (catalog_node_id, version, config_snapshot, change_summary, created_by)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (catalog_node_id, version) DO NOTHING
        """,
        node.id, node.version, json.dumps(node.model_dump(mode="json")), change_summary, node.author,
    )


def _node_from_manifest(manifest: dict) -> CatalogNode:
    fields: dict[str, Any] = {key: manifest[key] for key in _CONTENT_KEYS}
    return CatalogNode(
        name=manifest["name"], version=manifest["version"], author=PLATFORM_AUTHOR, **fields
    )


def _manifest_content_hash(manifest: dict) -> str:
    return _hash_fields({key: manifest[key] for key in _CONTENT_KEYS})


def _row_content_hash(row: asyncpg.Record) -> str:
    secrets = row["required_secrets"]
    fields = {key: row[key] for key in _CONTENT_KEYS}
    fields["required_secrets"] = json.loads(secrets) if isinstance(secrets, str) else secrets
    fields["reads"], fields["writes"], fields["tags"] = (
        list(fields["reads"]), list(fields["writes"]), list(fields["tags"])
    )
    return _hash_fields(fields)


def _hash_fields(fields: dict) -> str:
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
