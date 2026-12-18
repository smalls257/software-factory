from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Request

from ..models import FieldType, StateFieldDef

router = APIRouter(prefix="/api/state-fields", tags=["state-fields"])


class CreateStateFieldRequest(BaseModel):
    name: str
    field_type: FieldType
    description: str = ""
    constraints: dict = Field(default_factory=dict)
    default_value: object = None


class UpdateStateFieldRequest(BaseModel):
    description: str | None = None
    constraints: dict | None = None
    default_value: object = None


@router.get("", response_model=list[StateFieldDef])
async def list_fields(
    request: Request,
    field_type: str | None = None,
    is_active: bool | None = None,
) -> list[StateFieldDef]:
    repo = request.app.state.state_field_repo
    return await repo.list_all(field_type=field_type, is_active=is_active)


@router.get("/{name}", response_model=StateFieldDef)
async def get_field(request: Request, name: str) -> StateFieldDef:
    repo = request.app.state.state_field_repo
    field = await repo.get_by_name(name)
    if not field:
        raise HTTPException(status_code=404, detail=f"State field '{name}' not found")
    return field


@router.post("", response_model=StateFieldDef, status_code=201)
async def create_field(request: Request, body: CreateStateFieldRequest) -> StateFieldDef:
    repo = request.app.state.state_field_repo
    existing = await repo.get_by_name(body.name)
    if existing:
        raise HTTPException(status_code=409, detail=f"State field '{body.name}' already exists")
    field = StateFieldDef(**body.model_dump())
    return await repo.create(field)


@router.put("/{name}", response_model=StateFieldDef)
async def update_field(request: Request, name: str, body: UpdateStateFieldRequest) -> StateFieldDef:
    repo = request.app.state.state_field_repo
    # exclude_unset (not exclude_none): default_value is nullable — a field
    # can go from "has a default" back to "no default". exclude_none would
    # drop an explicit default_value: null the same as an omitted field,
    # silently no-op'ing the clear (tracker #72).
    updates = {k: v for k, v in body.model_dump(exclude_unset=True).items()}
    updated = await repo.update(name, updates)
    if not updated:
        raise HTTPException(status_code=404, detail=f"State field '{name}' not found")
    return updated


@router.delete("/{name}", status_code=204)
async def deactivate_field(request: Request, name: str) -> None:
    repo = request.app.state.state_field_repo
    found = await repo.deactivate(name)
    if not found:
        raise HTTPException(status_code=404, detail=f"State field '{name}' not found")
