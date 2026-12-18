from __future__ import annotations

import pytest

from src.models import McpServer, McpTransport


class FakeMcpServerRepository:
    def __init__(self) -> None:
        self._servers: dict[str, McpServer] = {}

    async def create(self, server: McpServer) -> McpServer:
        if server.name in self._servers:
            raise ValueError(f"Server '{server.name}' already exists")
        self._servers[server.name] = server
        return server

    async def get_by_name(self, name: str) -> McpServer | None:
        return self._servers.get(name)

    async def list_all(self, *, is_active: bool | None = None) -> list[McpServer]:
        result = list(self._servers.values())
        if is_active is not None:
            result = [s for s in result if s.is_active == is_active]
        return sorted(result, key=lambda s: s.name)

    async def update(self, name: str, updates: dict) -> McpServer | None:
        server = self._servers.get(name)
        if not server:
            return None
        data = server.model_dump()
        data.update(updates)
        updated = McpServer(**data)
        self._servers[name] = updated
        return updated

    async def delete(self, name: str) -> bool:
        if name not in self._servers:
            return False
        del self._servers[name]
        return True


@pytest.mark.asyncio
async def test_create_and_get():
    repo = FakeMcpServerRepository()
    server = McpServer(name="output_tools", transport=McpTransport.STDIO, command="python", is_system=True)
    created = await repo.create(server)
    assert created.name == "output_tools"
    fetched = await repo.get_by_name("output_tools")
    assert fetched is not None
    assert fetched.transport == McpTransport.STDIO
    assert fetched.is_system is True


@pytest.mark.asyncio
async def test_list_all():
    repo = FakeMcpServerRepository()
    await repo.create(McpServer(name="a_server", transport=McpTransport.STDIO))
    await repo.create(McpServer(name="b_server", transport=McpTransport.SSE, url="http://localhost:8080"))
    result = await repo.list_all()
    assert len(result) == 2
    assert result[0].name == "a_server"


@pytest.mark.asyncio
async def test_update():
    repo = FakeMcpServerRepository()
    await repo.create(McpServer(name="my_server", transport=McpTransport.STDIO))
    updated = await repo.update("my_server", {"description": "Updated desc"})
    assert updated is not None
    assert updated.description == "Updated desc"


@pytest.mark.asyncio
async def test_update_nonexistent_returns_none():
    repo = FakeMcpServerRepository()
    result = await repo.update("ghost", {"description": "x"})
    assert result is None


@pytest.mark.asyncio
async def test_delete():
    repo = FakeMcpServerRepository()
    await repo.create(McpServer(name="temp", transport=McpTransport.STDIO))
    assert await repo.delete("temp") is True
    assert await repo.get_by_name("temp") is None


@pytest.mark.asyncio
async def test_delete_nonexistent_returns_false():
    repo = FakeMcpServerRepository()
    assert await repo.delete("ghost") is False
