"""What a resolved closure gains before it is hashed: artifacts, provider and engine snapshots, secrets."""
from __future__ import annotations

from src.implementations.pin_engine_snapshot import snapshot_closure_engines
from src.implementations.pin_provider_snapshot import snapshot_closure_providers
from src.implementations.pin_registry_hydrator import hydrate_closure_artifacts
from src.implementations.pin_required_secrets import with_loop_required_secrets


async def snapshot_resolved_closure(conn, namespace: str, closure: dict, loop_version: dict, bound_params: dict) -> dict:
    closure = await hydrate_closure_artifacts(conn, namespace, closure, loop_version=loop_version)
    # Reads raw provider rows on purpose: this is the one internal reader. The registry holds
    # only references (migration 061), so the snapshot copies names, never values.
    closure = await snapshot_closure_providers(conn, closure)
    closure = snapshot_closure_engines(closure, bound_params.get("engine"))
    return with_loop_required_secrets(closure, loop_version)
