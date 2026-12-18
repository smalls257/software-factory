"""FastAPI router for Plugins registry CRUD and enable/disable toggle."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..models.artifact_models import CreatePluginRequest, Plugin, UpdatePluginRequest

router = APIRouter(prefix="/api/plugins", tags=["plugins"])


@router.get("", response_model=list[Plugin])
async def list_plugins(
    request: Request,
    enabled: bool | None = None,
    kind: str | None = None,
    source_id: str | None = None,
    namespace: str = "local",
) -> list[Plugin]:
    repo = request.app.state.plugin_repo
    return await repo.list_all(
        namespace=namespace, enabled=enabled, kind=kind, source_id=source_id
    )


@router.post("", response_model=Plugin, status_code=201)
async def create_plugin(request: Request, body: CreatePluginRequest) -> Plugin:
    repo = request.app.state.plugin_repo
    if await repo.get_by_name(body.name, namespace=body.namespace):
        raise HTTPException(status_code=409, detail=f"Plugin '{body.name}' already exists")
    return await repo.create(Plugin(**body.model_dump()))


@router.get("/{name}", response_model=Plugin)
async def get_plugin(request: Request, name: str, namespace: str = "local") -> Plugin:
    repo = request.app.state.plugin_repo
    plugin = await repo.get_by_name(name, namespace=namespace)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{name}' not found")
    return plugin


@router.put("/{name}", response_model=Plugin)
async def update_plugin(
    request: Request, name: str, body: UpdatePluginRequest, namespace: str = "local"
) -> Plugin:
    repo = request.app.state.plugin_repo
    updates = body.model_dump(exclude_unset=True)
    updated = await repo.update(name, updates, namespace=namespace)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Plugin '{name}' not found")
    return updated


@router.delete("/{name}", status_code=204)
async def delete_plugin(request: Request, name: str, namespace: str = "local") -> None:
    repo = request.app.state.plugin_repo
    deleted = await repo.delete(name, namespace=namespace)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Plugin '{name}' not found")


@router.post("/{name}/toggle", response_model=Plugin)
async def toggle_plugin(request: Request, name: str, namespace: str = "local") -> Plugin:
    repo = request.app.state.plugin_repo
    toggled = await repo.toggle(name, namespace=namespace)
    if not toggled:
        raise HTTPException(status_code=404, detail=f"Plugin '{name}' not found")
    return toggled
