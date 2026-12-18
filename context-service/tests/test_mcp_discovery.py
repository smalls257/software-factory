from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.mcp_client import McpDiscoveryError, discover_mcp_server_tools
from src.mcp_discovery import reconcile_tools
from src.models import McpServer, McpTransport, ToolDef
from src.routers.mcp_servers import router as mcp_router
from tests.test_mcp_discovery_stdio import STDIO_ECHO_SERVER, operator_allows
from tests.test_mcp_server_repository import FakeMcpServerRepository
from tests.test_tool_repository import FakeToolRepository


@pytest.mark.asyncio
async def test_reconcile_new_tools():
    existing: list[ToolDef] = []
    discovered = [
        {"name": "read_file", "description": "Read a file", "inputSchema": {"type": "object"}},
        {"name": "write_file", "description": "Write a file", "inputSchema": {"type": "object"}},
    ]
    result = reconcile_tools(existing, discovered, server_id="server-1")
    assert len(result["created"]) == 2
    assert len(result["updated"]) == 0
    assert len(result["removed"]) == 0
    assert result["created"][0].name == "read_file"
    assert result["created"][0].server_id == "server-1"
    assert result["created"][0].input_schema == {"type": "object"}


@pytest.mark.asyncio
async def test_reconcile_updates_input_schema():
    existing = [
        ToolDef(name="read_file", server_id="server-1", input_schema={"type": "string"}, description="Custom desc"),
    ]
    discovered = [
        {"name": "read_file", "description": "New desc from server", "inputSchema": {"type": "object"}},
    ]
    result = reconcile_tools(existing, discovered, server_id="server-1")
    assert len(result["created"]) == 0
    assert len(result["updated"]) == 1
    updated_tool = result["updated"][0]
    assert updated_tool.input_schema == {"type": "object"}
    assert updated_tool.description == "Custom desc"


@pytest.mark.asyncio
async def test_reconcile_marks_removed():
    existing = [
        ToolDef(name="old_tool", server_id="server-1"),
    ]
    discovered = []
    result = reconcile_tools(existing, discovered, server_id="server-1")
    assert len(result["created"]) == 0
    assert len(result["removed"]) == 1
    assert result["removed"][0].name == "old_tool"
    assert result["removed"][0].is_active is False


@pytest.mark.asyncio
async def test_reconcile_reactivates_a_tool_the_server_lists_again():
    existing = [
        ToolDef(name="back_again", server_id="server-1", is_active=False),
    ]
    discovered = [
        {"name": "back_again", "description": "Still here", "inputSchema": {}},
    ]
    result = reconcile_tools(existing, discovered, server_id="server-1")
    assert len(result["updated"]) == 1
    assert result["updated"][0].is_active is True
    assert result["updated"][0].id == existing[0].id


def _http_response(status: bytes, content_type: bytes, body: bytes, extra_headers: bytes = b"") -> bytes:
    return (
        b"HTTP/1.1 " + status + b"\r\nContent-Type: " + content_type
        + b"\r\nContent-Length: " + str(len(body)).encode()
        + extra_headers + b"\r\n\r\n" + body
    )


async def _read_http_request(reader: asyncio.StreamReader) -> tuple[str, dict[str, str], bytes]:
    raw_head = await reader.readuntil(b"\r\n\r\n")
    lines = raw_head.decode("utf-8", errors="replace").split("\r\n")
    req_line = lines[0]
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    length = int(headers.get("content-length", "0"))
    body = await reader.readexactly(length) if length else b""
    return req_line, headers, body


@pytest.mark.asyncio
async def test_discover_streamable_http_json_and_sse_body_and_errors():
    seen_session_ids: list[str | None] = []
    mode = "json"

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        req_line, headers, body = await _read_http_request(reader)
        path = req_line.split(" ")[1]
        if path == "/fail500":
            writer.write(_http_response(b"500 Internal Server Error", b"text/plain", b"err"))
        elif path == "/slow":
            await asyncio.sleep(1.0)
        elif mode == "rpc_error":
            payload = json.loads(body)
            writer.write(_http_response(b"200 OK", b"application/json", json.dumps({
                "jsonrpc": "2.0", "id": payload.get("id"), "error": {"code": -32000, "message": "bad rpc"}
            }).encode()))
        else:
            payload = json.loads(body)
            method = payload.get("method")
            seen_session_ids.append(headers.get("mcp-session-id"))
            if method == "initialize":
                res_obj = {"jsonrpc": "2.0", "id": payload["id"], "result": {"protocolVersion": "2024-11-05", "capabilities": {}}}
                if mode == "sse_body":
                    sse_bytes = f"event: message\ndata: {json.dumps(res_obj)}\n\n".encode()
                    writer.write(_http_response(b"200 OK", b"text/event-stream", sse_bytes, b"\r\nMcp-Session-Id: sess-42"))
                else:
                    writer.write(_http_response(b"200 OK", b"application/json", json.dumps(res_obj).encode(), b"\r\nMcp-Session-Id: sess-42"))
            elif method == "notifications/initialized":
                writer.write(_http_response(b"202 Accepted", b"application/json", b""))
            else:
                res_obj = {"jsonrpc": "2.0", "id": payload["id"], "result": {"tools": [{"name": "http_tool", "inputSchema": {}}]}}
                writer.write(_http_response(b"200 OK", b"application/json", json.dumps(res_obj).encode()))
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        srv = McpServer(name="http-srv", transport=McpTransport.STREAMABLE_HTTP, url=f"http://127.0.0.1:{port}/mcp")
        tools = await discover_mcp_server_tools(srv, timeout_s=5.0)
        assert [t["name"] for t in tools] == ["http_tool"]
        assert seen_session_ids[1:] == ["sess-42", "sess-42"]

        mode = "sse_body"
        tools_sse = await discover_mcp_server_tools(srv, timeout_s=5.0)
        assert [t["name"] for t in tools_sse] == ["http_tool"]

        mode = "rpc_error"
        with pytest.raises(McpDiscoveryError, match="bad rpc") as exc_rpc:
            await discover_mcp_server_tools(srv, timeout_s=5.0)
        assert exc_rpc.value.status_code == 502

        fail_srv = McpServer(name="fail-http", transport=McpTransport.STREAMABLE_HTTP, url=f"http://127.0.0.1:{port}/fail500")
        with pytest.raises(McpDiscoveryError) as exc_500:
            await discover_mcp_server_tools(fail_srv, timeout_s=5.0)
        assert exc_500.value.status_code == 502

        slow_srv = McpServer(name="slow-http", transport=McpTransport.STREAMABLE_HTTP, url=f"http://127.0.0.1:{port}/slow")
        with pytest.raises(McpDiscoveryError) as exc_slow:
            await discover_mcp_server_tools(slow_srv, timeout_s=0.2)
        assert exc_slow.value.status_code == 504
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_discover_sse_transport_end_to_end():
    sse_queue: asyncio.Queue[bytes] = asyncio.Queue()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        req_line, _headers, body = await _read_http_request(reader)
        method_path = " ".join(req_line.split(" ")[:2])
        if method_path == "GET /sse":
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\n\r\n")
            writer.write(b"event: endpoint\ndata: /messages?session=1\n\n")
            await writer.drain()
            for _ in range(2):
                chunk = await sse_queue.get()
                writer.write(chunk)
                await writer.drain()
            writer.close()
        else:
            payload = json.loads(body)
            writer.write(_http_response(b"202 Accepted", b"text/plain", b"accepted"))
            await writer.drain()
            writer.close()
            if payload.get("method") == "initialize":
                msg = {"jsonrpc": "2.0", "id": payload["id"], "result": {"protocolVersion": "2024-11-05", "capabilities": {}}}
                await sse_queue.put(f"event: message\ndata: {json.dumps(msg)}\n\n".encode())
            elif payload.get("method") == "tools/list":
                msg = {"jsonrpc": "2.0", "id": payload["id"], "result": {"tools": [{"name": "sse_tool", "inputSchema": {}}]}}
                await sse_queue.put(f"event: message\ndata: {json.dumps(msg)}\n\n".encode())

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        srv = McpServer(name="sse-srv", transport=McpTransport.SSE, url=f"http://127.0.0.1:{port}/sse")
        tools = await discover_mcp_server_tools(srv, timeout_s=5.0)
        assert [t["name"] for t in tools] == ["sse_tool"]
    finally:
        server.close()
        await server.wait_closed()


def test_mcp_servers_router_discover_real_stdio_and_error_mapping(tmp_path: Path, monkeypatch):
    script = tmp_path / "echo_mcp.py"
    script.write_text(STDIO_ECHO_SERVER, encoding="utf-8")
    operator_allows(monkeypatch, sys.executable, str(script))

    server_repo = FakeMcpServerRepository()
    tool_repo = FakeToolRepository()
    asyncio.run(server_repo.create(McpServer(
        name="real-stdio", transport=McpTransport.STDIO, command=sys.executable, args=[str(script)],
    )))
    asyncio.run(server_repo.create(McpServer(name="broken-stdio", transport=McpTransport.STDIO, command=None)))

    app = FastAPI()
    app.include_router(mcp_router)
    app.state.mcp_server_repo = server_repo
    app.state.tool_repo = tool_repo
    client = TestClient(app)

    res_ok = client.post("/api/mcp-servers/real-stdio/discover")
    assert res_ok.status_code == 200
    assert res_ok.json()["created"] == ["echo_one", "echo_two"]

    res_fail = client.post("/api/mcp-servers/broken-stdio/discover")
    assert res_fail.status_code == 502


def _discovery_client(monkeypatch, listings: dict[str, list[dict]]):
    server_repo, tool_repo = FakeMcpServerRepository(), FakeToolRepository()
    for name in listings:
        asyncio.run(server_repo.create(McpServer(name=name, transport=McpTransport.STDIO, command="x")))

    async def fake_list(server):
        return listings[server.name]

    monkeypatch.setattr("src.routers.mcp_servers.connect_and_list_tools", fake_list)
    app = FastAPI()
    app.include_router(mcp_router)
    app.state.mcp_server_repo, app.state.tool_repo = server_repo, tool_repo
    return TestClient(app), tool_repo


def test_two_servers_exposing_the_same_tool_name_both_discover(monkeypatch):
    search = [{"name": "search", "inputSchema": {}}]
    client, tool_repo = _discovery_client(monkeypatch, {"srv-a": search, "srv-b": search})

    assert client.post("/api/mcp-servers/srv-a/discover").status_code == 200
    second = client.post("/api/mcp-servers/srv-b/discover")

    assert second.status_code == 200 and second.json()["created"] == ["search"]
    assert len(asyncio.run(tool_repo.list_all(is_active=True))) == 2


def test_rediscovery_reactivates_a_tool_that_came_back(monkeypatch):
    listings = {"srv-a": [{"name": "search", "inputSchema": {}}]}
    client, tool_repo = _discovery_client(monkeypatch, listings)
    client.post("/api/mcp-servers/srv-a/discover")
    listings["srv-a"] = []
    assert client.post("/api/mcp-servers/srv-a/discover").json()["removed"] == ["search"]
    assert asyncio.run(tool_repo.list_all(is_active=True)) == []

    listings["srv-a"] = [{"name": "search", "inputSchema": {"type": "object"}}]
    client.post("/api/mcp-servers/srv-a/discover")

    (tool,) = asyncio.run(tool_repo.list_all(is_active=True))
    assert tool.name == "search" and tool.input_schema == {"type": "object"}


def test_removing_a_tool_on_one_server_leaves_the_same_name_on_the_other(monkeypatch):
    search = [{"name": "search", "inputSchema": {}}]
    listings = {"srv-a": search, "srv-b": search}
    client, tool_repo = _discovery_client(monkeypatch, listings)
    client.post("/api/mcp-servers/srv-a/discover")
    client.post("/api/mcp-servers/srv-b/discover")

    listings["srv-a"] = []
    client.post("/api/mcp-servers/srv-a/discover")

    (remaining,) = asyncio.run(tool_repo.list_all(is_active=True))
    assert remaining.name == "search"
