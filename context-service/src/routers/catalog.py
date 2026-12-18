from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, HTTPException, Request

from ..models import (
    CatalogNode, CatalogNodeVersion, CreateCatalogNodeRequest,
    UpdateCatalogNodeRequest,
)
from ..seed_actions import load_action_manifests

router = APIRouter(prefix="/api/catalog/nodes", tags=["catalog"])

# Must match factory/script_node.py SUPPORTED_RUNTIMES: a runtime the worker cannot run
# is a node that stores fine and fails every run.
SUPPORTED_SCRIPT_RUNTIMES = frozenset({"python"})


@lru_cache(maxsize=1)
def _declared_function_refs() -> frozenset[str]:
    """function_refs the worker image can actually import, from the generated action manifests."""
    return frozenset(m["function_ref"] for m in load_action_manifests() if m.get("function_ref"))


def _require_declared_function_ref(function_ref: str | None) -> None:
    if function_ref and function_ref not in _declared_function_refs():
        raise HTTPException(
            status_code=422,
            detail=f"function_ref {function_ref!r} is not a declared action; "
                   "define a script node (runtime + source_code) instead",
        )


def _require_runnable_script(runtime: str | None, source_code: str | None) -> None:
    if not runtime:
        return
    if runtime not in SUPPORTED_SCRIPT_RUNTIMES:
        raise HTTPException(status_code=422, detail=f"Unsupported runtime {runtime!r}; supported: {sorted(SUPPORTED_SCRIPT_RUNTIMES)}")
    if not (source_code or "").strip():
        raise HTTPException(status_code=422, detail="A script node needs non-empty source_code")


async def _validate_field_refs(request: Request, body) -> None:
    state_field_repo = getattr(request.app.state, "state_field_repo", None)
    if not state_field_repo:
        return
    all_fields = {f.name for f in await state_field_repo.list_all(is_active=True)}
    for field_list_name in ("reads", "writes"):
        unknown = [f for f in (getattr(body, field_list_name, None) or []) if f not in all_fields]
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown state fields in {field_list_name}: {unknown}",
            )


@router.get("", response_model=list[CatalogNode])
async def list_nodes(
    request: Request,
    node_type: str | None = None,
    tags: str | None = None,
) -> list[CatalogNode]:
    repo = request.app.state.catalog_repo
    tag_list = tags.split(",") if tags else None
    return await repo.list_all(node_type=node_type, tags=tag_list)


@router.get("/{name}", response_model=CatalogNode)
async def get_node(request: Request, name: str) -> CatalogNode:
    repo = request.app.state.catalog_repo
    node = await repo.get_by_name(name)
    if not node:
        raise HTTPException(status_code=404, detail=f"Catalog node '{name}' not found")
    return node


@router.get("/{name}/versions", response_model=list[CatalogNodeVersion])
async def list_versions(request: Request, name: str) -> list[CatalogNodeVersion]:
    repo = request.app.state.catalog_repo
    node = await repo.get_by_name(name)
    if not node:
        raise HTTPException(status_code=404, detail=f"Catalog node '{name}' not found")
    return await repo.list_versions(name)


@router.post("", response_model=CatalogNode, status_code=201)
async def create_node(request: Request, body: CreateCatalogNodeRequest) -> CatalogNode:
    repo = request.app.state.catalog_repo
    existing = await repo.get_by_name(body.name)
    if existing:
        raise HTTPException(status_code=409, detail=f"Catalog node '{body.name}' already exists")
    await _validate_field_refs(request, body)
    _require_declared_function_ref(body.function_ref)
    _require_runnable_script(body.runtime, body.source_code)
    node = CatalogNode(**body.model_dump())
    return await repo.create(node)


@router.put("/{name}", response_model=CatalogNode)
async def update_node(
    request: Request, name: str, body: UpdateCatalogNodeRequest
) -> CatalogNode:
    repo = request.app.state.catalog_repo
    existing = await repo.get_by_name(name)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Catalog node '{name}' not found")
    await _validate_field_refs(request, body)
    # exclude_unset (not exclude_none): a caller sending gate_policy: null must
    # be able to clear a declared policy back to "not declared" (migration 038).
    # exclude_none would drop that null and make it indistinguishable from the
    # field being omitted entirely, silently no-op'ing the clear (tracker #69).
    updates = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k not in ("change_summary", "node_type")}
    _validate_update(existing, body, updates)
    updated = await repo.update(name, updates, body.change_summary)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Catalog node '{name}' not found")
    return updated


def _validate_update(existing: CatalogNode, body: UpdateCatalogNodeRequest, updates: dict) -> None:
    # Kind decides which engine runs the node; changing it under a pinned name rewrites
    # what every pin of that name means. A new kind is a new node name.
    if body.node_type is not None and body.node_type != existing.node_type:
        raise HTTPException(status_code=409, detail="node_type cannot change; create a new node instead")
    if "function_ref" in updates:
        _require_declared_function_ref(updates["function_ref"])
    effective = existing.model_copy(update=updates)
    _require_runnable_script(effective.runtime, effective.source_code)


@router.delete("/{name}", status_code=204)
async def deactivate_node(request: Request, name: str) -> None:
    repo = request.app.state.catalog_repo
    found = await repo.deactivate(name)
    if not found:
        raise HTTPException(status_code=404, detail=f"Catalog node '{name}' not found")
