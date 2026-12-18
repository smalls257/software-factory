"""Stdio MCP discovery against real child processes, under the operator allowlists (F-06)."""
from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

import pytest

from src.mcp_client import McpDiscoveryError, discover_mcp_server_tools
from src.models import McpServer, McpTransport


def operator_allows(monkeypatch, *argv: str) -> None:
    # An operator-configured allowlist of whole command lines (F-06); the tests spawn the interpreter running them.
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", shlex.join(argv))



STDIO_ECHO_SERVER = """
import json, os, sys
initialized = False
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}}}), flush=True)
    elif method == "notifications/initialized":
        initialized = True
    elif method == "tools/list":
        assert initialized
        cursor = (msg.get("params") or {}).get("cursor")
        if cursor is None:
            print(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": {
                "tools": [{"name": "echo_one", "description": os.environ.get("TEST_ENV_TAG", ""), "inputSchema": {"type": "object"}}],
                "nextCursor": "page2",
            }}), flush=True)
        else:
            print(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": {
                "tools": [{"name": "echo_two", "description": "second", "inputSchema": {"type": "object"}}],
            }}), flush=True)
"""


@pytest.mark.asyncio
async def test_discover_stdio_real_python_server_with_pagination(tmp_path: Path, monkeypatch):
    script = tmp_path / "echo_mcp.py"
    script.write_text(STDIO_ECHO_SERVER, encoding="utf-8")
    operator_allows(monkeypatch, sys.executable, str(script))
    monkeypatch.setenv("MCP_STDIO_ENV_ALLOWLIST", "TEST_ENV_TAG")
    server = McpServer(
        name="stdio-echo",
        transport=McpTransport.STDIO,
        command=sys.executable,
        args=[str(script)],
        env_vars={"TEST_ENV_TAG": "env-propagated"},
    )
    tools = await discover_mcp_server_tools(server, timeout_s=5.0)
    assert [t["name"] for t in tools] == ["echo_one", "echo_two"]
    assert tools[0]["description"] == "env-propagated"


@pytest.mark.asyncio
async def test_discover_stdio_timeout_kills_process_and_raises_504(tmp_path: Path, monkeypatch):
    pid_file = tmp_path / "child.pid"
    hanging_script = tmp_path / "hang.py"
    hanging_script.write_text(
        f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(30)\n",
        encoding="utf-8",
    )
    operator_allows(monkeypatch, sys.executable, str(hanging_script))
    server = McpServer(name="hang-srv", transport=McpTransport.STDIO, command=sys.executable, args=[str(hanging_script)])
    with pytest.raises(McpDiscoveryError) as exc_info:
        await discover_mcp_server_tools(server, timeout_s=0.3)
    assert exc_info.value.status_code == 504
    pid = int(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.asyncio
async def test_discover_stdio_crash_and_missing_command_fail_loudly(tmp_path: Path, monkeypatch):
    crash = tmp_path / "crash.py"
    crash.write_text("import sys; sys.stderr.write('boom on stderr'); sys.exit(1)\n", encoding="utf-8")
    operator_allows(monkeypatch, sys.executable, str(crash))
    server = McpServer(name="crash-srv", transport=McpTransport.STDIO, command=sys.executable, args=[str(crash)])
    with pytest.raises(McpDiscoveryError, match="boom on stderr") as exc_info:
        await discover_mcp_server_tools(server, timeout_s=5.0)
    assert exc_info.value.status_code == 502

    no_cmd = McpServer(name="empty-cmd", transport=McpTransport.STDIO, command=None)
    with pytest.raises(McpDiscoveryError, match="no command"):
        await discover_mcp_server_tools(no_cmd)


@pytest.mark.asyncio
async def test_a_leftover_child_uid_setting_cannot_break_discovery(tmp_path: Path, monkeypatch):
    # The uid drop needed CAP_SETUID the shipped image never had, so setting it turned every discovery into a
    # spawn failure while promising isolation (Paper Tiger). The setting is gone; a stale value must be inert.
    script = tmp_path / "echo_mcp.py"
    script.write_text(STDIO_ECHO_SERVER, encoding="utf-8")
    operator_allows(monkeypatch, sys.executable, str(script))
    monkeypatch.setenv("MCP_STDIO_CHILD_UID", "10002")
    server = McpServer(name="stdio-echo", transport=McpTransport.STDIO, command=sys.executable, args=[str(script)])
    assert [t["name"] for t in await discover_mcp_server_tools(server, timeout_s=5.0)] == ["echo_one", "echo_two"]
