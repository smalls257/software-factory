from __future__ import annotations

import pytest

from src.models import ToolDef


class FakeToolRepository:
    """Mirrors ToolRepository: a tool is identified by id; its name is unique per server."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDef] = {}

    async def create(self, tool: ToolDef) -> ToolDef:
        if any(t.name == tool.name and t.server_id == tool.server_id for t in self._tools.values()):
            raise ValueError(f"tool '{tool.name}' already exists on server '{tool.server_id}'")
        self._tools[tool.id] = tool
        return tool

    async def get_by_id(self, tool_id: str) -> ToolDef | None:
        return self._tools.get(tool_id)

    async def get_by_name(self, name: str, *, server_id: str | None = None) -> ToolDef | None:
        for tool in self._tools.values():
            if tool.name == name and tool.is_active and server_id in (None, tool.server_id):
                return tool
        return None

    async def list_all(self, *, is_active: bool | None = None, server_id: str | None = None) -> list[ToolDef]:
        result = list(self._tools.values())
        if is_active is not None:
            result = [t for t in result if t.is_active == is_active]
        if server_id is not None:
            result = [t for t in result if t.server_id == server_id]
        return result

    async def update(self, tool_id: str, updates: dict) -> ToolDef | None:
        tool = self._tools.get(tool_id)
        if not tool:
            return None
        updated = ToolDef(**{**tool.model_dump(), **updates})
        self._tools[tool_id] = updated
        return updated

    async def deactivate(self, tool_id: str) -> bool:
        if tool_id not in self._tools:
            return False
        self._tools[tool_id] = self._tools[tool_id].model_copy(update={"is_active": False})
        return True


@pytest.mark.asyncio
async def test_create_and_get():
    repo = FakeToolRepository()
    tool = ToolDef(name="submit_review", server_id="server-1", description="Review tool")
    created = await repo.create(tool)
    assert created.name == "submit_review"
    assert created.server_id == "server-1"
    fetched = await repo.get_by_name("submit_review")
    assert fetched is not None


@pytest.mark.asyncio
async def test_list_all():
    repo = FakeToolRepository()
    await repo.create(ToolDef(name="tool_a", server_id="s1"))
    await repo.create(ToolDef(name="tool_b", server_id="s2"))
    result = await repo.list_all()
    assert len(result) == 2


@pytest.mark.asyncio
async def test_list_filter_by_server():
    repo = FakeToolRepository()
    await repo.create(ToolDef(name="tool_a", server_id="s1"))
    await repo.create(ToolDef(name="tool_b", server_id="s2"))
    result = await repo.list_all(server_id="s1")
    assert len(result) == 1
    assert result[0].name == "tool_a"


@pytest.mark.asyncio
async def test_update():
    repo = FakeToolRepository()
    created = await repo.create(ToolDef(name="git", server_id="s1"))
    updated = await repo.update(created.id, {"description": "Git ops"})
    assert updated is not None
    assert updated.description == "Git ops"


@pytest.mark.asyncio
async def test_deactivate():
    repo = FakeToolRepository()
    created = await repo.create(ToolDef(name="git", server_id="s1"))
    assert await repo.deactivate(created.id) is True
    tool = await repo.get_by_id(created.id)
    assert tool is not None
    assert tool.is_active is False


@pytest.mark.asyncio
async def test_input_schema_roundtrip():
    repo = FakeToolRepository()
    tool = ToolDef(
        name="submit_coder_report",
        server_id="output-server-id",
        description="Structured output tool",
        input_schema={
            "type": "object",
            "properties": {"status": {"type": "string"}},
            "required": ["status"],
        },
    )
    await repo.create(tool)
    fetched = await repo.get_by_name("submit_coder_report")
    assert fetched is not None
    assert fetched.input_schema is not None
    assert fetched.input_schema["required"] == ["status"]
    assert fetched.server_id == "output-server-id"
