#!/usr/bin/env python3
"""Loopback host Claude CLI bridge (127.0.0.1:${HOST_CLI_BRIDGE_PORT:-8099}, host Enterprise SSO)."""
from __future__ import annotations

import asyncio, hmac, json, logging, os, shutil, sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

try:
    from scripts import _cli_bridge_access as _access
    from scripts import _claude_bridge_mcp as _mcp
except ImportError:
    import _cli_bridge_access as _access  # type: ignore[no-redef]
    import _claude_bridge_mcp as _mcp  # type: ignore[no-redef]
logger = logging.getLogger("local_claude_bridge")
PTY_WRAP_PATH = _mcp.REPO_ROOT / "factory" / "pty_wrap.py"
_STREAM_LIMIT = 4 * 1024 * 1024
app = FastAPI(title="Local Host Claude Bridge", version="1.0.0")

class ChatRequest(BaseModel):
    message: str = ""
    prompt: str | None = None
    system_prompt: str | None = None
    model: str | None = None
    mcp_json: str | None = None
    mcp_servers: dict[str, Any] | None = None
    conversation_id: str | None = None
    orchestrator_url: str | None = None
    cwd: str | None = None
    workspace: str | None = None
    max_turns: int | None = None
    permission_mode: str = "bypassPermissions"

def get_bridge_token() -> str:
    return _access.configured_token()
def get_claude_executable() -> str:
    return os.environ.get("CLAUDE_EXECUTABLE") or "claude"

def require_bridge_token(request: Request) -> None:
    if not get_bridge_token():
        raise HTTPException(status_code=503, detail=_access.token_problem())
    auth = request.headers.get("authorization") or ""
    token = request.headers.get("x-bridge-token") or (auth[7:].strip() if auth.lower().startswith("bearer ") else "")
    if not token or not hmac.compare_digest(token, get_bridge_token()):
        logger.warning("Rejected unauthorized HTTP request: path=%s", request.url.path)
        raise HTTPException(status_code=401, detail="Invalid or missing X-Bridge-Token")

@app.get("/v1/health", dependencies=[Depends(require_bridge_token)])
async def health() -> dict[str, object]:
    claude_bin = get_claude_executable()
    resolved = shutil.which(claude_bin)
    version = await _probe_claude_version(resolved) if resolved else None
    ok = version is not None
    return {"status": "ok" if ok else "missing_binary", "connected": ok, "executable": claude_bin, "version": version, "auth_mode": "host_enterprise_login"}

@app.get("/v1/models", dependencies=[Depends(require_bridge_token)])
async def list_models() -> dict[str, object]:
    return {"object": "list", "data": [{"id": mid, "object": "model"} for mid in ("sonnet", "opus", "haiku")]}

@app.post("/v1/chat", dependencies=[Depends(require_bridge_token)])
async def chat(body: ChatRequest) -> StreamingResponse:
    cmd, env, staging_dir, run_cwd = _prepare_chat_invocation(body)
    return StreamingResponse(_stream_chat_events(cmd, env, staging_dir, run_cwd, raw_stream=False), media_type="application/x-ndjson")

@app.post("/run", dependencies=[Depends(require_bridge_token)])
async def run_raw_stream(body: ChatRequest) -> StreamingResponse:
    cmd, env, staging_dir, run_cwd = _prepare_chat_invocation(body)
    return StreamingResponse(_stream_chat_events(cmd, env, staging_dir, run_cwd, raw_stream=True), media_type="application/x-ndjson")

@app.websocket("/v1/pty")
async def pty_session(websocket: WebSocket, cols: int = 100, rows: int = 28, cwd: str | None = None) -> None:
    if not await _authenticate_ws(websocket):
        return
    resolved, work_dir = shutil.which(get_claude_executable()), (cwd or str(_mcp.REPO_ROOT))
    if resolved is None or not os.path.isdir(work_dir) or not _access.cwd_allowed(work_dir):
        await _deny_ws(websocket, status_code=400 if resolved else 503, detail="Invalid cwd or missing claude binary")
        return
    await websocket.accept()
    cmd = [sys.executable, str(PTY_WRAP_PATH), str(max(10, cols)), str(max(5, rows)), resolved]
    proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=_mcp.build_claude_env(), cwd=work_dir)
    await _bridge_pty_streams(websocket, proc)

def _prepare_chat_invocation(body: ChatRequest) -> tuple[list[str], dict[str, str], Path | None, str]:
    claude_bin = get_claude_executable()
    resolved = shutil.which(claude_bin)
    if resolved is None:
        raise HTTPException(status_code=503, detail=f"Claude executable '{claude_bin}' not found")
    mcp_raw = body.mcp_json or (json.dumps({"mcpServers": body.mcp_servers}) if body.mcp_servers else None)
    try:
        mcp_path, staging_dir = _mcp.stage_rewritten_mcp_config(mcp_raw, body.orchestrator_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid mcp_json: {exc}") from exc
    extra = {"CONVERSATION_ID": body.conversation_id} if body.conversation_id else None
    return _build_chat_command(resolved, body, mcp_path), _mcp.build_claude_env(extra), staging_dir, _run_cwd(body)

def _run_cwd(body: ChatRequest) -> str:
    target = body.cwd or body.workspace
    if target and not _access.cwd_allowed(target):
        raise HTTPException(status_code=400, detail="cwd is outside the bridge's allowed roots")
    return target if (target and os.path.isdir(target)) else str(_mcp.REPO_ROOT)

async def _probe_claude_version(resolved_bin: str) -> str | None:
    proc = await asyncio.create_subprocess_exec(resolved_bin, "--version", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=_mcp.build_claude_env())
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.0)
        return (stdout.decode(errors="replace").strip() or "unknown") if proc.returncode == 0 else None
    except TimeoutError:
        return None
    finally:
        await _mcp.terminate_process(proc)

def _build_chat_command(resolved_bin: str, body: ChatRequest, mcp_path: Path | None) -> list[str]:
    mode = body.permission_mode if body.permission_mode in ("bypassPermissions", "acceptEdits") else "bypassPermissions"
    cmd = [resolved_bin, "-p", body.prompt if body.prompt is not None else body.message, "--output-format", "stream-json", "--verbose", "--permission-mode", mode]
    for flag, val in (("--system-prompt", body.system_prompt), ("--model", body.model), ("--max-turns", str(body.max_turns) if body.max_turns and body.max_turns > 0 else None), ("--mcp-config", str(mcp_path) if mcp_path else None)):
        if val:
            cmd.extend([flag, val])
    return cmd

async def _stream_chat_events(cmd: list[str], env: dict[str, str], staging_dir: Path | None, cwd: str, *, raw_stream: bool) -> AsyncIterator[str]:
    proc: asyncio.subprocess.Process | None = None
    acc = _mcp.StreamAccumulator()
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env, cwd=cwd, limit=_STREAM_LIMIT)
        assert proc.stdout is not None
        async for raw in proc.stdout:
            decoded = raw.decode(errors="replace")
            for out in ([decoded] if raw_stream else [json.dumps(i) + "\n" for i in acc.feed_line(decoded)]):
                yield out
        err_raw = (await proc.stderr.read()).decode(errors="replace").strip() if proc.stderr is not None else ""
        if await proc.wait() != 0:
            yield json.dumps({"type": "error", "error": err_raw or f"claude exited {proc.returncode}"}) + "\n"
        if not raw_stream:
            yield json.dumps(acc.finalize()) + "\n"
    finally:
        if proc is not None:
            await _mcp.terminate_process(proc)
        _mcp.cleanup_staging_dir(staging_dir)

async def _authenticate_ws(websocket: WebSocket) -> bool:
    # Header only: a token in the URL lands in logs and history, and a page can open a WebSocket without CORS.
    expected, token = get_bridge_token(), websocket.headers.get("x-bridge-token") or ""
    if not expected:
        await _deny_ws(websocket, status_code=503, detail=_access.token_problem() or "")
    elif not hmac.compare_digest(token, expected):
        logger.warning("Rejected unauthorized WebSocket request: path=%s", websocket.url.path)
        await _deny_ws(websocket, status_code=401, detail="Invalid or missing bridge token")
    elif not _access.origin_allowed(websocket.headers.get("origin")):
        logger.warning("Rejected WebSocket from foreign origin: %s", websocket.headers.get("origin"))
        await _deny_ws(websocket, status_code=403, detail="Origin not allowed")
    else:
        return True
    return False

async def _deny_ws(websocket: WebSocket, *, status_code: int, detail: str) -> None:
    if "websocket.http.response" in (websocket.scope.get("extensions") or {}):
        await websocket.send_denial_response(JSONResponse({"detail": detail}, status_code=status_code))
    else:
        await websocket.close(code=4000 + status_code, reason=detail)

async def _bridge_pty_streams(websocket: WebSocket, proc: asyncio.subprocess.Process) -> None:
    tasks = {asyncio.create_task(_pty_to_ws(proc, websocket)), asyncio.create_task(_ws_to_pty(websocket, proc))}
    try:
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    finally:
        await _mcp.terminate_process(proc)

async def _pty_to_ws(proc: asyncio.subprocess.Process, websocket: WebSocket) -> None:
    assert proc.stdout is not None
    while chunk := await proc.stdout.read(4096):
        await websocket.send_bytes(chunk)

async def _ws_to_pty(websocket: WebSocket, proc: asyncio.subprocess.Process) -> None:
    assert proc.stdin is not None
    try:
        while (msg := await websocket.receive()).get("type") != "websocket.disconnect":
            if payload := (msg.get("bytes") if msg.get("bytes") is not None else (msg.get("text") or "").encode()):
                proc.stdin.write(payload)
                await proc.stdin.drain()
    except WebSocketDisconnect:
        return

def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if problem := _access.token_problem():
        sys.exit(f"local_claude_bridge: {problem}")
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("HOST_CLI_BRIDGE_PORT", "8099")), log_level="info")
if __name__ == "__main__":
    main()
