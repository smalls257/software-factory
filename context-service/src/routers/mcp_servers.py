from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Request

from ..core.secret_view import present_env
from ..models import McpServer, McpTransport
from .secret_guard import reject_secret_literals
from ..mcp_client import McpDiscoveryError, discover_mcp_server_tools
from ..mcp_discovery import reconcile_tools
from ..mcp_stdio_policy import stdio_command_problem, stdio_env_problem

router = APIRouter(prefix="/api/mcp-servers", tags=["mcp-servers"])


class CreateMcpServerRequest(BaseModel):
    name: str
    description: str = ""
    transport: McpTransport
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env_vars: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    default_permissions: dict = Field(default_factory=dict)


class UpdateMcpServerRequest(BaseModel):
    description: str | None = None
    command: str | None = None
    args: list[str] | None = None
    env_vars: dict[str, str] | None = None
    url: str | None = None
    headers: dict[str, str] | None = None
    default_permissions: dict | None = None


async def connect_and_list_tools(server: McpServer) -> list[dict]:
    """Connect to an MCP server and return its tools/list response."""
    return await discover_mcp_server_tools(server)


class DiscoveryResult(BaseModel):
    created: list[str] = Field(default_factory=list)
    updated: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)


# The old "***" echo restored the stored value on update (F-07): a caller could make the
# service resend a secret it never saw. References replace it; the service holds no values.
_MASK = "***"


def _presented(server: McpServer) -> McpServer:
    return server.model_copy(update={
        "env_vars": present_env("mcp", server.name, server.env_vars),
        "headers": present_env("mcp", server.name, server.headers),
    })


def _require_references(*secret_maps: dict | None) -> None:
    for secret_map in secret_maps:
        if _MASK in (secret_map or {}).values():
            raise HTTPException(status_code=422, detail="send a secret:// reference, not the masked value")
    reject_secret_literals(*secret_maps)


def _require_allowed_command(command: str | None, args: list[str] | None = None) -> None:
    if problem := stdio_command_problem(command, args or []):
        raise HTTPException(status_code=422, detail=problem)


def _require_allowed_env(env_vars: dict | None) -> None:
    if problem := stdio_env_problem(env_vars or {}):
        raise HTTPException(status_code=422, detail=problem)


async def _require_allowed_update(repo, name: str, updates: dict) -> None:
    """The launch that would result from the update, not just the field that changed."""
    existing = await repo.get_by_name(name)
    if existing is None:
        return
    command = updates.get("command", existing.command)
    if "command" in updates or "args" in updates:
        _require_allowed_command(command, updates.get("args", existing.args))
    if command and "env_vars" in updates:
        _require_allowed_env(updates["env_vars"])


async def _reject_system_edit(repo, name: str) -> None:
    server = await repo.get_by_name(name)
    if server and server.is_system:
        raise HTTPException(status_code=403, detail=f"Cannot modify system server '{name}'")


@router.get("", response_model=list[McpServer])
async def list_servers(request: Request, is_active: bool | None = None) -> list[McpServer]:
    repo = request.app.state.mcp_server_repo
    return [_presented(s) for s in await repo.list_all(is_active=is_active)]


@router.get("/{name}", response_model=McpServer)
async def get_server(request: Request, name: str) -> McpServer:
    repo = request.app.state.mcp_server_repo
    server = await repo.get_by_name(name)
    if not server:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")
    return _presented(server)


@router.post("", response_model=McpServer, status_code=201)
async def create_server(request: Request, body: CreateMcpServerRequest) -> McpServer:
    repo = request.app.state.mcp_server_repo
    existing = await repo.get_by_name(body.name)
    if existing:
        raise HTTPException(status_code=409, detail=f"MCP server '{body.name}' already exists")
    _require_references(body.env_vars, body.headers)
    _require_allowed_command(body.command, body.args)
    if body.command:
        _require_allowed_env(body.env_vars)
    server = McpServer(**body.model_dump())
    return _presented(await repo.create(server))


@router.put("/{name}", response_model=McpServer)
async def update_server(request: Request, name: str, body: UpdateMcpServerRequest) -> McpServer:
    repo = request.app.state.mcp_server_repo
    # exclude_unset (not exclude_none): command/url are both nullable — a
    # server switching transport needs to clear the field its new transport
    # doesn't use. exclude_none would drop an explicit null the same as an
    # omitted field, silently no-op'ing the clear (tracker #72).
    updates = body.model_dump(exclude_unset=True)
    await _reject_system_edit(repo, name)
    _require_references(updates.get("env_vars"), updates.get("headers"))
    await _require_allowed_update(repo, name, updates)
    updated = await repo.update(name, updates)
    if not updated:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")
    return _presented(updated)


@router.delete("/{name}", status_code=204)
async def delete_server(request: Request, name: str) -> None:
    repo = request.app.state.mcp_server_repo
    server = await repo.get_by_name(name)
    if not server:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")
    if server.is_system:
        raise HTTPException(status_code=403, detail=f"Cannot delete system server '{name}'")
    await repo.delete(name)


@router.post("/{name}/discover", response_model=DiscoveryResult)
async def discover_tools(request: Request, name: str) -> DiscoveryResult:
    server_repo = request.app.state.mcp_server_repo
    tool_repo = request.app.state.tool_repo

    server = await server_repo.get_by_name(name)
    if not server:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")

    try:
        discovered = await connect_and_list_tools(server)
    except McpDiscoveryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    existing = await tool_repo.list_all(server_id=server.id)
    result = reconcile_tools(existing, discovered, server_id=server.id)

    for tool in result.created:
        await tool_repo.create(tool)
    for tool in result.updated:
        await tool_repo.update(tool.id, {"input_schema": tool.input_schema, "is_active": True})
    for tool in result.removed:
        await tool_repo.deactivate(tool.id)

    return DiscoveryResult(
        created=[t.name for t in result.created],
        updated=[t.name for t in result.updated],
        removed=[t.name for t in result.removed],
    )
