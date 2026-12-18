"""FastAPI router for Prompts registry CRUD."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..models.artifact_models import CreatePromptRequest, Prompt, UpdatePromptRequest

router = APIRouter(prefix="/api/prompts", tags=["prompts"])


@router.get("", response_model=list[Prompt])
async def list_prompts(
    request: Request,
    is_active: bool | None = None,
    source_id: str | None = None,
    namespace: str = "local",
) -> list[Prompt]:
    repo = request.app.state.prompt_repo
    return await repo.list_all(namespace=namespace, is_active=is_active, source_id=source_id)


@router.post("", response_model=Prompt, status_code=201)
async def create_prompt(request: Request, body: CreatePromptRequest) -> Prompt:
    repo = request.app.state.prompt_repo
    if await repo.get_by_name(body.name, namespace=body.namespace):
        raise HTTPException(status_code=409, detail=f"Prompt '{body.name}' already exists")
    return await repo.create(Prompt(**body.model_dump()))


@router.get("/{name:path}", response_model=Prompt)
async def get_prompt(request: Request, name: str, namespace: str = "local") -> Prompt:
    repo = request.app.state.prompt_repo
    prompt = await repo.get_by_name(name, namespace=namespace)
    if not prompt:
        raise HTTPException(status_code=404, detail=f"Prompt '{name}' not found")
    return prompt


@router.put("/{name:path}", response_model=Prompt)
async def update_prompt(
    request: Request, name: str, body: UpdatePromptRequest, namespace: str = "local"
) -> Prompt:
    repo = request.app.state.prompt_repo
    updates = body.model_dump(exclude_unset=True)
    updated = await repo.update(name, updates, namespace=namespace)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Prompt '{name}' not found")
    return updated


@router.delete("/{name:path}", status_code=204)
async def delete_prompt(request: Request, name: str, namespace: str = "local") -> None:
    repo = request.app.state.prompt_repo
    deleted = await repo.delete(name, namespace=namespace)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Prompt '{name}' not found")
