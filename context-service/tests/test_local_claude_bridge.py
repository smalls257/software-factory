"""Tests for scripts/local_claude_bridge.py and scripts/_claude_bridge_mcp.py.

Uses a deterministic local Python fake-claude executable ($0.00 external API cost)
to verify loopback token enforcement, /v1/health, /v1/models, /v1/chat NDJSON
streaming + ANTHROPIC_API_KEY scrubbing + MCP container URL/path rewriting +
0700 staging cleanup, and /v1/pty WebSocket interactive relay + 5-byte resize frames.
"""
from __future__ import annotations

import asyncio
import json
import os
import stat
import struct
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from scripts._claude_bridge_mcp import REPO_ROOT, terminate_process
from scripts.local_claude_bridge import app


FAKE_CLAUDE_SOURCE = textwrap.dedent(
    """\
    #!{python}
    import fcntl, json, os, stat, struct, sys, termios

    args = sys.argv[1:]
    if "--version" in args:
        print("2.1.99 (Claude Code)")
        sys.exit(0)

    if "-p" in args:
        prompt = args[args.index("-p") + 1]
        model = args[args.index("--model") + 1] if "--model" in args else "default"
        sys_prompt = args[args.index("--system-prompt") + 1] if "--system-prompt" in args else ""
        mcp_info = None
        if "--mcp-config" in args:
            mcp_path = args[args.index("--mcp-config") + 1]
            dir_mode = stat.S_IMODE(os.stat(os.path.dirname(mcp_path)).st_mode)
            file_mode = stat.S_IMODE(os.stat(mcp_path).st_mode)
            with open(mcp_path, encoding="utf-8") as fh:
                mcp_data = json.load(fh)
            mcp_info = {{
                "mcp_path": mcp_path,
                "staging_dir": os.path.dirname(mcp_path),
                "dir_mode": oct(dir_mode),
                "file_mode": oct(file_mode),
                "mcp_data": mcp_data,
            }}
        audit_file = os.environ.get("FAKE_CLAUDE_AUDIT_FILE")
        if audit_file:
            with open(audit_file, "w", encoding="utf-8") as af:
                json.dump({{
                    "has_anthropic_api_key": "ANTHROPIC_API_KEY" in os.environ,
                    "anthropic_api_key": os.environ.get("ANTHROPIC_API_KEY"),
                    "prompt": prompt,
                    "model": model,
                    "system_prompt": sys_prompt,
                    "args": args,
                    "mcp_info": mcp_info,
                }}, af)

        assistant_evt = {{
            "type": "assistant",
            "message": {{
                "content": [
                    {{"type": "text", "text": f"SSO reply to: {{prompt}}"}},
                    {{
                        "type": "tool_use",
                        "id": "toolu_bridge_01",
                        "name": "mcp__orchestrator_tools__log_response",
                        "input": {{"status": "ok"}},
                    }},
                ],
                "usage": {{"input_tokens": 12, "output_tokens": 8}},
            }},
        }}
        result_evt = {{
            "type": "result",
            "subtype": "success",
            "result": f"SSO reply to: {{prompt}}",
            "num_turns": 2,
            "usage": {{"input_tokens": 20, "output_tokens": 15}},
        }}
        print(json.dumps(assistant_evt), flush=True)
        print(json.dumps(result_evt), flush=True)
        sys.exit(0)

    def read_winsize():
        packed = fcntl.ioctl(0, termios.TIOCGWINSZ, b"\\x00" * 8)
        rows, cols, _, _ = struct.unpack("HHHH", packed)
        return cols, rows

    cols, rows = read_winsize()
    has_key = "ANTHROPIC_API_KEY" in os.environ
    sys.stdout.write(f"PTY_READY cols={{cols}} rows={{rows}} api_key={{has_key}}\\n")
    sys.stdout.flush()

    for line in sys.stdin:
        cmd = line.strip()
        if cmd == "size":
            c, r = read_winsize()
            sys.stdout.write(f"SIZE cols={{c}} rows={{r}}\\n")
            sys.stdout.flush()
        elif cmd == "exit":
            sys.stdout.write("BYE\\n")
            sys.stdout.flush()
            break
        else:
            sys.stdout.write(f"ECHO:{{cmd}}\\n")
            sys.stdout.flush()
    """
)


@pytest.fixture
def fake_claude_bin(tmp_path: Path) -> Path:
    script = tmp_path / "fake_claude"
    script.write_text(FAKE_CLAUDE_SOURCE.format(python=sys.executable), encoding="utf-8")
    script.chmod(0o755)
    return script


@pytest.fixture
def bridge_client(monkeypatch: pytest.MonkeyPatch, fake_claude_bin: Path) -> TestClient:
    monkeypatch.setenv("HOST_CLI_BRIDGE_TOKEN", "test-bridge-secret")
    monkeypatch.setenv("CLAUDE_EXECUTABLE", str(fake_claude_bin))
    monkeypatch.delenv("BRIDGE_ALLOW_API_KEY", raising=False)
    return TestClient(app)


def _auth_headers(token: str = "test-bridge-secret") -> dict[str, str]:
    return {"X-Bridge-Token": token}


def test_http_endpoints_reject_missing_or_wrong_bridge_token_with_401(bridge_client: TestClient) -> None:
    assert bridge_client.get("/v1/health").status_code == 401
    assert bridge_client.get("/v1/health", headers=_auth_headers("wrong-token")).status_code == 401
    assert bridge_client.get("/v1/models").status_code == 401
    assert bridge_client.post("/v1/chat", json={"message": "hi"}).status_code == 401


def test_websocket_pty_rejects_invalid_token_with_401(bridge_client: TestClient) -> None:
    with pytest.raises((WebSocketDenialResponse, WebSocketDisconnect)) as exc_info:
        with bridge_client.websocket_connect("/v1/pty?token=wrong-token"):
            pass
    if isinstance(exc_info.value, WebSocketDenialResponse):
        assert exc_info.value.status_code == 401
    else:
        assert exc_info.value.code == 4401


def test_health_reports_ok_and_version_with_valid_executable(
    bridge_client: TestClient, fake_claude_bin: Path
) -> None:
    resp = bridge_client.get("/v1/health", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "connected": True,
        "executable": str(fake_claude_bin),
        "version": "2.1.99 (Claude Code)",
        "auth_mode": "host_enterprise_login",
    }


def test_health_reports_missing_binary_when_executable_absent(
    bridge_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_EXECUTABLE", "/nonexistent/claude-binary-xyz")
    resp = bridge_client.get("/v1/health", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "missing_binary",
        "connected": False,
        "executable": "/nonexistent/claude-binary-xyz",
        "version": None,
        "auth_mode": "host_enterprise_login",
    }


def test_models_returns_openai_compatible_claude_aliases(bridge_client: TestClient) -> None:
    resp = bridge_client.get("/v1/models", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {
        "object": "list",
        "data": [
            {"id": "sonnet", "object": "model"},
            {"id": "opus", "object": "model"},
            {"id": "haiku", "object": "model"},
        ],
    }


def test_chat_streams_ndjson_scrubs_api_key_and_rewrites_container_mcp_config(
    bridge_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    audit_path = tmp_path / "audit.json"
    monkeypatch.setenv("FAKE_CLAUDE_AUDIT_FILE", str(audit_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-stale-must-be-scrubbed")
    monkeypatch.delenv("HOST_ORCHESTRATOR_URL", raising=False)

    container_mcp = json.dumps({
        "settings": {"toolPrefix": "none", "directTools": True},
        "mcpServers": {
            "orchestrator_tools": {
                "command": "python",
                "args": ["-m", "factory.mcp_servers.orchestrator_tools", "/pkg/factory/config.json"],
                "env": {
                    "ORCHESTRATOR_URL": "http://orchestrator:8080",
                    "ORCHESTRATOR_API_KEY": "orch-key-123",
                    "PYTHONPATH": "/pkg",
                    "PEM_PATH": "/factory/software-factory.pem",
                },
            }
        },
    })

    resp = bridge_client.post(
        "/v1/chat",
        headers=_auth_headers(),
        json={
            "message": "Summarize architecture",
            "system_prompt": "You are architect",
            "model": "sonnet",
            "mcp_json": container_mcp,
            "conversation_id": "conv-123",
            "orchestrator_url": "http://orchestrator:8080",
        },
    )
    assert resp.status_code == 200
    events = [json.loads(line) for line in resp.text.splitlines() if line.strip()]
    assert events == [
        {"type": "text_delta", "text": "SSO reply to: Summarize architecture"},
        {
            "type": "tool_use",
            "id": "toolu_bridge_01",
            "name": "mcp__orchestrator_tools__log_response",
            "input": {"status": "ok"},
        },
        {"type": "done", "text": "SSO reply to: Summarize architecture", "tokens": 35, "turns": 2},
    ]

    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    assert audit["has_anthropic_api_key"] is False
    assert audit["anthropic_api_key"] is None
    assert audit["model"] == "sonnet"
    assert audit["system_prompt"] == "You are architect"
    assert "--permission-mode" in audit["args"]

    mcp_info = audit["mcp_info"]
    assert mcp_info["dir_mode"] == "0o700"
    assert mcp_info["file_mode"] == "0o600"
    assert not Path(mcp_info["staging_dir"]).exists(), "staging dir must be cleaned up in finally"

    server = mcp_info["mcp_data"]["mcpServers"]["orchestrator_tools"]
    assert server["command"] == sys.executable
    assert server["args"] == [
        "-m",
        "factory.mcp_servers.orchestrator_tools",
        f"{REPO_ROOT}/factory/config.json",
    ]
    assert server["env"]["ORCHESTRATOR_URL"] == "http://localhost:3000"
    assert server["env"]["PYTHONPATH"] == str(REPO_ROOT)
    assert server["env"]["PEM_PATH"] == f"{REPO_ROOT}/factory/software-factory.pem"


def test_pty_websocket_relays_io_scrubs_api_key_and_applies_5_byte_resize_frame(
    bridge_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-stale-pty-key")

    def recv_until(ws, needle: str) -> str:
        collected = ""
        for _ in range(30):
            collected += ws.receive_bytes().decode("utf-8", errors="replace")
            if needle in collected:
                return collected
        raise AssertionError(f"Did not receive {needle!r} in PTY output: {collected!r}")

    url = "/v1/pty?cols=100&rows=28"
    with bridge_client.websocket_connect(url, headers=_auth_headers()) as ws:
        banner = recv_until(ws, "PTY_READY")
        assert "cols=100 rows=28 api_key=False" in banner

        resize_frame = struct.pack("<BHH", 0x00, 132, 42)
        ws.send_bytes(resize_frame)
        ws.send_text("size\n")
        resized_out = recv_until(ws, "SIZE cols=")
        assert "SIZE cols=132 rows=42" in resized_out

        ws.send_text("ping-host-pty\n")
        echoed = recv_until(ws, "ECHO:ping-host-pty")
        assert "ECHO:ping-host-pty" in echoed

        ws.send_text("exit\n")
        bye = recv_until(ws, "BYE")
        assert "BYE" in bye


async def test_terminate_process_closes_the_pipes_even_when_cancelled():
    stubborn = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); time.sleep(60)"
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", stubborn, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    await proc.stdout.readline()

    cleanup = asyncio.create_task(terminate_process(proc))
    await asyncio.sleep(0.1)
    cleanup.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cleanup

    assert proc._transport.is_closing()
    await proc.wait()
