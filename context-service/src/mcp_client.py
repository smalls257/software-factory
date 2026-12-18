"""Real MCP tool discovery client over stdio, Streamable HTTP, and SSE."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import urljoin

import httpx
from .core.secret_view import without_secret_refs
from .mcp_rpc import HTTP_HEADERS, INIT_PARAMS, McpDiscoveryError, extract_result, paginate_tools, rpc_message
from .mcp_stdio_policy import hide_service_secrets_from_children, stdio_child_env, stdio_command_problem, stdio_env_problem
from .models import McpServer, McpTransport


async def _stdio_write(proc: asyncio.subprocess.Process, payload: dict[str, Any], server_name: str) -> None:
    assert proc.stdin is not None
    proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
    try:
        await proc.stdin.drain()
    except (ConnectionResetError, BrokenPipeError) as exc:
        # A server that crashes on start can exit before our first write lands; its stderr is the real error.
        raise await _closed_stdout_error(proc, server_name) from exc


async def _closed_stdout_error(proc: asyncio.subprocess.Process, server_name: str) -> McpDiscoveryError:
    err = (await proc.stderr.read()).decode("utf-8", errors="replace").strip() if proc.stderr else ""
    return McpDiscoveryError(f"MCP server '{server_name}' closed stdout unexpectedly" + (f": {err}" if err else ""))


async def _stdio_read(proc: asyncio.subprocess.Process, req_id: int, server_name: str) -> dict[str, Any]:
    assert proc.stdout is not None
    while True:
        raw = await proc.stdout.readline()
        if not raw:
            raise await _closed_stdout_error(proc, server_name)
        if line := raw.decode("utf-8", errors="replace").strip():
            msg = json.loads(line)
            if isinstance(msg, dict) and msg.get("id") == req_id:
                return msg


async def _stdio_session(proc: asyncio.subprocess.Process, server_name: str) -> list[dict]:
    await _stdio_write(proc, rpc_message("initialize", 1, INIT_PARAMS), server_name)
    extract_result(await _stdio_read(proc, 1, server_name), server_name)
    await _stdio_write(proc, rpc_message("notifications/initialized"), server_name)
    async def call_page(req_id: int, params: dict[str, Any]) -> dict[str, Any]:
        await _stdio_write(proc, rpc_message("tools/list", req_id, params), server_name)
        return await _stdio_read(proc, req_id, server_name)
    return await paginate_tools(call_page, server_name)


async def _discover_stdio(server: McpServer, timeout_s: float) -> list[dict]:
    _require_launchable_stdio(server)
    proc = await _spawn_stdio(server)
    try:
        return await asyncio.wait_for(_stdio_session(proc, server.name), timeout=timeout_s)
    except (asyncio.TimeoutError, TimeoutError) as exc:
        raise McpDiscoveryError(f"MCP stdio discovery timed out after {timeout_s}s for '{server.name}'", status_code=504) from exc
    except json.JSONDecodeError as exc:
        raise McpDiscoveryError(f"Invalid JSON from MCP server '{server.name}': {exc}") from exc
    finally:
        await _reap(proc)


def _require_launchable_stdio(server: McpServer) -> None:
    if not server.command:
        raise McpDiscoveryError(f"MCP server '{server.name}' has no command configured")
    if problem := stdio_command_problem(server.command, server.args) or stdio_env_problem(server.env_vars):
        raise McpDiscoveryError(f"MCP server '{server.name}': {problem}", status_code=403)


async def _spawn_stdio(server: McpServer) -> asyncio.subprocess.Process:
    try:
        hide_service_secrets_from_children()
        return await asyncio.create_subprocess_exec(
            server.command, *server.args, env=stdio_child_env(without_secret_refs(server.env_vars)),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise McpDiscoveryError(f"Failed to spawn MCP server '{server.name}': {exc}") from exc


async def _reap(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        proc.kill()
        await proc.wait()


def _parse_http_jsonrpc(resp: httpx.Response, req_id: int, server_name: str) -> dict[str, Any]:
    if "text/event-stream" in resp.headers.get("content-type", "").lower():
        for line in resp.text.splitlines():
            if line.startswith("data:") and (payload := line[5:].strip()):
                if isinstance(msg := json.loads(payload), dict) and msg.get("id") == req_id:
                    return msg
        raise McpDiscoveryError(f"No JSON-RPC response id={req_id} in SSE body from '{server_name}'")
    msg = resp.json()
    if not isinstance(msg, dict):
        raise McpDiscoveryError(f"Invalid JSON-RPC payload from '{server_name}'")
    return msg


async def _discover_streamable_http(server: McpServer, timeout_s: float) -> list[dict]:
    if not server.url:
        raise McpDiscoveryError(f"MCP server '{server.name}' has no url configured")
    headers = {**without_secret_refs(server.headers), **HTTP_HEADERS}
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        resp = await client.post(server.url, headers=headers, json=rpc_message("initialize", 1, INIT_PARAMS))
        resp.raise_for_status()
        extract_result(_parse_http_jsonrpc(resp, 1, server.name), server.name)
        if sid := resp.headers.get("mcp-session-id"):
            headers["Mcp-Session-Id"] = sid
        (await client.post(server.url, headers=headers, json=rpc_message("notifications/initialized"))).raise_for_status()
        async def call_page(req_id: int, params: dict[str, Any]) -> dict[str, Any]:
            r = await client.post(server.url, headers=headers, json=rpc_message("tools/list", req_id, params))
            r.raise_for_status()
            return _parse_http_jsonrpc(r, req_id, server.name)
        return await paginate_tools(call_page, server.name)


async def _next_sse_event(lines_iter) -> tuple[str, str]:
    event_name, data_lines = "message", []
    async for raw in lines_iter:
        line = raw.rstrip("\r")
        if line == "":
            if data_lines:
                return event_name, "\n".join(data_lines)
            event_name = "message"
        elif line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
    raise McpDiscoveryError("MCP SSE stream closed before expected event")


async def _sse_rpc(client: httpx.AsyncClient, post_url: str, headers: dict, lines_iter, payload: dict) -> dict[str, Any]:
    resp = await client.post(post_url, headers=headers, json=payload)
    resp.raise_for_status()
    if resp.content and "application/json" in resp.headers.get("content-type", "").lower():
        return resp.json()
    while True:
        ev, data = await _next_sse_event(lines_iter)
        if ev == "message" and isinstance(msg := json.loads(data), dict) and msg.get("id") == payload["id"]:
            return msg


async def _sse_session(server: McpServer, timeout_s: float) -> list[dict]:
    if not server.url:
        raise McpDiscoveryError(f"MCP server '{server.name}' has no url configured")
    post_headers = {**without_secret_refs(server.headers), **HTTP_HEADERS}
    async with httpx.AsyncClient(timeout=timeout_s) as client, client.stream("GET", server.url, headers={**without_secret_refs(server.headers), "Accept": "text/event-stream"}) as stream:
        stream.raise_for_status()
        lines_iter = stream.aiter_lines()
        ev, endpoint_data = await _next_sse_event(lines_iter)
        if ev != "endpoint" or not endpoint_data:
            raise McpDiscoveryError(f"Expected SSE 'endpoint' event from '{server.name}', got {ev!r}")
        post_url = urljoin(server.url, endpoint_data)
        extract_result(await _sse_rpc(client, post_url, post_headers, lines_iter, rpc_message("initialize", 1, INIT_PARAMS)), server.name)
        (await client.post(post_url, headers=post_headers, json=rpc_message("notifications/initialized"))).raise_for_status()
        return await paginate_tools(lambda i, p: _sse_rpc(client, post_url, post_headers, lines_iter, rpc_message("tools/list", i, p)), server.name)


async def discover_mcp_server_tools(server: McpServer, timeout_s: float = 15.0) -> list[dict]:
    """Connect to an MCP server over stdio, streamable_http, or sse and return tools/list."""
    transport = server.transport.value if isinstance(server.transport, McpTransport) else str(server.transport)
    if transport == "stdio":
        return await _discover_stdio(server, timeout_s)
    try:
        if transport in ("streamable_http", "http"):
            return await _discover_streamable_http(server, timeout_s)
        if transport == "sse":
            return await asyncio.wait_for(_sse_session(server, timeout_s), timeout=timeout_s)
    except McpDiscoveryError:
        raise
    except (httpx.TimeoutException, asyncio.TimeoutError, TimeoutError) as exc:
        raise McpDiscoveryError(f"MCP discovery timed out after {timeout_s}s for '{server.name}'", status_code=504) from exc
    except (httpx.HTTPError, json.JSONDecodeError, ValueError) as exc:
        raise McpDiscoveryError(f"MCP HTTP discovery failed for '{server.name}': {exc}", status_code=502) from exc
    raise McpDiscoveryError(f"Unsupported MCP transport: {transport!r}")
