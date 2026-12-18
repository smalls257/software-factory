"""FastAPI router for Skills registry CRUD."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..models.artifact_models import CreateSkillRequest, Skill, UpdateSkillRequest

router = APIRouter(prefix="/api/skills", tags=["skills"])


@router.get("", response_model=list[Skill])
async def list_skills(
    request: Request,
    is_active: bool | None = None,
    source_id: str | None = None,
    namespace: str = "local",
) -> list[Skill]:
    repo = request.app.state.skill_repo
    return await repo.list_all(namespace=namespace, is_active=is_active, source_id=source_id)


@router.post("", response_model=Skill, status_code=201)
async def create_skill(request: Request, body: CreateSkillRequest) -> Skill:
    repo = request.app.state.skill_repo
    if await repo.get_by_name(body.name, namespace=body.namespace):
        raise HTTPException(status_code=409, detail=f"Skill '{body.name}' already exists")
    return await repo.create(Skill(**body.model_dump()))


@router.get("/{name}", response_model=Skill)
async def get_skill(request: Request, name: str, namespace: str = "local") -> Skill:
    repo = request.app.state.skill_repo
    skill = await repo.get_by_name(name, namespace=namespace)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill '{name}' not found")
    return skill


@router.put("/{name}", response_model=Skill)
async def update_skill(
    request: Request, name: str, body: UpdateSkillRequest, namespace: str = "local"
) -> Skill:
    repo = request.app.state.skill_repo
    updates = body.model_dump(exclude_unset=True)
    updated = await repo.update(name, updates, namespace=namespace)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Skill '{name}' not found")
    return updated


@router.delete("/{name}", status_code=204)
async def delete_skill(request: Request, name: str, namespace: str = "local") -> None:
    repo = request.app.state.skill_repo
    deleted = await repo.delete(name, namespace=namespace)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Skill '{name}' not found")
