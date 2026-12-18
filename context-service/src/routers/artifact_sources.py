"""FastAPI router for Git-backed & external plugin artifact sources."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..git_sync import GitSyncError, sync_artifact_source
from ..models.artifact_models import (
    ArtifactSource,
    CreateArtifactSourceRequest,
    SyncOutcome,
    UpdateArtifactSourceRequest,
)

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("", response_model=list[ArtifactSource])
async def list_sources(
    request: Request, enabled: bool | None = None, namespace: str = "local"
) -> list[ArtifactSource]:
    repo = request.app.state.artifact_source_repo
    return await repo.list_all(namespace=namespace, enabled=enabled)


@router.post("", response_model=ArtifactSource, status_code=201)
async def create_source(
    request: Request, body: CreateArtifactSourceRequest
) -> ArtifactSource:
    repo = request.app.state.artifact_source_repo
    if await repo.get_by_name(body.name, namespace=body.namespace):
        raise HTTPException(status_code=409, detail=f"Artifact source '{body.name}' already exists")
    return await repo.create(ArtifactSource(**body.model_dump()))


@router.get("/{name}", response_model=ArtifactSource)
async def get_source(
    request: Request, name: str, namespace: str = "local"
) -> ArtifactSource:
    repo = request.app.state.artifact_source_repo
    source = await repo.get_by_name(name, namespace=namespace)
    if not source:
        raise HTTPException(status_code=404, detail=f"Artifact source '{name}' not found")
    return source


@router.put("/{name}", response_model=ArtifactSource)
async def update_source(
    request: Request, name: str, body: UpdateArtifactSourceRequest, namespace: str = "local"
) -> ArtifactSource:
    repo = request.app.state.artifact_source_repo
    updates = body.model_dump(exclude_unset=True)
    updated = await repo.update(name, updates, namespace=namespace)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Artifact source '{name}' not found")
    return updated


@router.delete("/{name}", status_code=204)
async def delete_source(
    request: Request, name: str, namespace: str = "local"
) -> None:
    repo = request.app.state.artifact_source_repo
    deleted = await repo.delete(name, namespace=namespace)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Artifact source '{name}' not found")


@router.post("/{name}/sync", response_model=SyncOutcome)
async def sync_source(
    request: Request, name: str, namespace: str = "local"
) -> SyncOutcome:
    state = request.app.state
    source = await state.artifact_source_repo.get_by_name(name, namespace=namespace)
    if not source:
        raise HTTPException(status_code=404, detail=f"Artifact source '{name}' not found")
    try:
        return await sync_artifact_source(
            source,
            source_repo=state.artifact_source_repo,
            skill_repo=state.skill_repo,
            prompt_repo=state.prompt_repo,
            plugin_repo=state.plugin_repo,
            mcp_server_repo=getattr(state, "mcp_server_repo", None),
            loop_repo=getattr(state, "loop_repo", None),
            agent_def_repo=getattr(state, "agent_definition_repo", None),
        )
    except GitSyncError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
