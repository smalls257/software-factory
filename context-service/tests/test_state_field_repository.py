from __future__ import annotations

import pytest

from src.models import FieldType, StateFieldDef


class FakeStateFieldRepository:
    """In-memory stub matching the real repository interface."""

    def __init__(self) -> None:
        self._fields: dict[str, StateFieldDef] = {}

    async def create(self, field: StateFieldDef) -> StateFieldDef:
        self._fields[field.name] = field
        return field

    async def get_by_name(self, name: str) -> StateFieldDef | None:
        return self._fields.get(name)

    async def list_all(self, *, field_type: str | None = None, is_active: bool | None = None) -> list[StateFieldDef]:
        result = list(self._fields.values())
        if field_type:
            result = [f for f in result if f.field_type.value == field_type]
        if is_active is not None:
            result = [f for f in result if f.is_active == is_active]
        return result

    async def update(self, name: str, updates: dict) -> StateFieldDef | None:
        field = self._fields.get(name)
        if not field:
            return None
        data = field.model_dump()
        data.update(updates)
        updated = StateFieldDef(**data)
        self._fields[name] = updated
        return updated

    async def deactivate(self, name: str) -> bool:
        if name not in self._fields:
            return False
        self._fields[name] = self._fields[name].model_copy(update={"is_active": False})
        return True


@pytest.mark.asyncio
async def test_create_and_get():
    repo = FakeStateFieldRepository()
    field = StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN, description="Whether gate checks passed")
    created = await repo.create(field)
    assert created.name == "gate_passed"
    fetched = await repo.get_by_name("gate_passed")
    assert fetched is not None
    assert fetched.field_type == FieldType.BOOLEAN


@pytest.mark.asyncio
async def test_list_all_filter_by_type():
    repo = FakeStateFieldRepository()
    await repo.create(StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN))
    await repo.create(StateFieldDef(name="pr_risk_score", field_type=FieldType.NUMBER))
    result = await repo.list_all(field_type="boolean")
    assert len(result) == 1
    assert result[0].name == "gate_passed"


@pytest.mark.asyncio
async def test_update():
    repo = FakeStateFieldRepository()
    await repo.create(StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN))
    updated = await repo.update("gate_passed", {"description": "Updated desc"})
    assert updated is not None
    assert updated.description == "Updated desc"


@pytest.mark.asyncio
async def test_update_nonexistent():
    repo = FakeStateFieldRepository()
    result = await repo.update("ghost", {"description": "x"})
    assert result is None


@pytest.mark.asyncio
async def test_deactivate():
    repo = FakeStateFieldRepository()
    await repo.create(StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN))
    assert await repo.deactivate("gate_passed") is True
    field = await repo.get_by_name("gate_passed")
    assert field is not None
    assert field.is_active is False
