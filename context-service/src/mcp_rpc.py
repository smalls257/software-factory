"""The JSON-RPC pieces every MCP transport shares: message shape, error type, tools/list paging."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

INIT_PARAMS = {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "context-service", "version": "1.0.0"}}
HTTP_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


class McpDiscoveryError(Exception):
    """Raised when MCP handshake or tools/list fails or times out."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def rpc_message(method: str, req_id: int | None = None, params: dict | None = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if req_id is not None: msg["id"] = req_id
    if params is not None: msg["params"] = params
    return msg


def extract_result(msg: dict[str, Any], server_name: str) -> dict[str, Any]:
    if msg.get("error") is not None:
        raise McpDiscoveryError(f"MCP server '{server_name}' returned error: {msg['error']}")
    result = msg.get("result")
    if not isinstance(result, dict):
        raise McpDiscoveryError(f"MCP server '{server_name}' returned invalid JSON-RPC result")
    return result


async def paginate_tools(
    call_rpc: Callable[[int, dict[str, Any]], Awaitable[dict[str, Any]]], server_name: str
) -> list[dict]:
    tools: list[dict] = []
    req_id, cursor = 2, None
    while True:
        result = extract_result(await call_rpc(req_id, {"cursor": cursor} if cursor else {}), server_name)
        page = result.get("tools")
        if not isinstance(page, list):
            raise McpDiscoveryError(f"MCP server '{server_name}' tools/list missing 'tools' array")
        tools.extend(page)
        cursor = result.get("nextCursor")
        if not cursor:
            return tools
        req_id += 1
