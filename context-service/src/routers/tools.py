from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Request

from ..models import ToolDef

router = APIRouter(prefix="/api/tools", tags=["tools"])


class CreateToolRequest(BaseModel):
    name: str
    server_id: str = ""
    description: str = ""
    permission_schema: dict = Field(default_factory=dict)


class UpdateToolRequest(BaseModel):
    description: str | None = None
    permission_schema: dict | None = None


@router.get("", response_model=list[ToolDef])
async def list_tools(request: Request, is_active: bool | None = None, server_id: str | None = None) -> list[ToolDef]:
    repo = request.app.state.tool_repo
    return await repo.list_all(is_active=is_active, server_id=server_id)


async def _resolve_one(repo, name: str, server_id: str | None) -> ToolDef:
    """A name is only unique within a server, so an ambiguous bare name is refused, not guessed."""
    matches = [t for t in await repo.list_all(is_active=True, server_id=server_id) if t.name == name]
    if not matches:
        raise HTTPException(status_code=404, detail=f"Tool '{name}' not found")
    if len(matches) > 1:
        raise HTTPException(status_code=409, detail=f"Tool '{name}' exists on several servers; pass server_id")
    return matches[0]


@router.get("/{name}", response_model=ToolDef)
async def get_tool(request: Request, name: str, server_id: str | None = None) -> ToolDef:
    return await _resolve_one(request.app.state.tool_repo, name, server_id)


@router.post("", response_model=ToolDef, status_code=201)
async def create_tool(request: Request, body: CreateToolRequest) -> ToolDef:
    repo = request.app.state.tool_repo
    existing = await repo.list_all()
    if any(t.name == body.name and t.server_id == body.server_id for t in existing):
        raise HTTPException(status_code=409, detail=f"Tool '{body.name}' already exists on this server")
    return await repo.create(ToolDef(**body.model_dump()))


@router.put("/{name}", response_model=ToolDef)
async def update_tool(request: Request, name: str, body: UpdateToolRequest, server_id: str | None = None) -> ToolDef:
    repo = request.app.state.tool_repo
    tool = await _resolve_one(repo, name, server_id)
    return await repo.update(tool.id, body.model_dump(exclude_none=True))


@router.delete("/{name}", status_code=204)
async def deactivate_tool(request: Request, name: str, server_id: str | None = None) -> None:
    repo = request.app.state.tool_repo
    tool = await _resolve_one(repo, name, server_id)
    await repo.deactivate(tool.id)
