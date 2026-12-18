#!/usr/bin/env python3
"""Pure-stdlib stdio MCP server: the read-only git view a reviewer needs, on either engine.

Violations prevented: Paper Tiger (S14 deleted the pi-only extension that served `get_diff` and
`get_log`, and `pull_request_reviewer@1` kept telling the model to call them; a live review then
asked for help because no tool returned the diff) and Distributed Monolith (one implementation per
engine, drifting). Like the submit server, this file imports the standard library only and is
copied into any sandbox as is (see `factory.engines.platform_servers`).

The two tools are fixed to what changed on this branch (`origin/main...HEAD`): a reviewer sees the
change under review and nothing it could use to rewrite history.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

DEFAULT_PROTOCOL_VERSION = "2024-11-05"
REPO_ENV = "FACTORY_REVIEW_REPO"
_BASE = "origin/main"
_TOOLS = [
    {"name": "get_diff",
     "description": "Returns the full diff between origin/main and the current branch HEAD. Optionally filter to a specific file path.",
     "inputSchema": {"type": "object", "properties": {"path": {
         "type": "string", "description": "File path to limit the diff to (relative to repo root). Omit for full diff."}}}},
    {"name": "get_log", "description": "Returns the commit log between origin/main and the current branch HEAD.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def _tool_result(text: str, *, is_error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _git(repo: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=60)


def _git_args(name: str, arguments: dict[str, Any]) -> list[str] | None:
    if name == "get_diff":
        path = arguments.get("path")
        return ["diff", f"{_BASE}...HEAD", *(["--", str(path)] if path else [])]
    if name == "get_log":
        return ["log", f"{_BASE}..HEAD", "--oneline"]
    return None


def _call_tool(params: dict[str, Any], repo: str) -> dict[str, Any]:
    name = str(params.get("name") or "")
    arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
    args = _git_args(name, arguments)
    if args is None:
        return _tool_result(f"unknown tool {name!r}; this server offers get_diff and get_log", is_error=True)
    completed = _git(repo, args)
    if completed.returncode != 0:
        # A failed git call is reported as a failure, never as an empty change set.
        return _tool_result(f"git {' '.join(args)} failed (exit {completed.returncode}): {completed.stderr.strip()}", is_error=True)
    empty = "(no changes)" if name == "get_diff" else "(no commits)"
    return _tool_result(completed.stdout.strip() or empty)


def _initialize_result(params: dict[str, Any]) -> dict[str, Any]:
    version = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
    return {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": "factory-review-git", "version": "1.0.0"}}


def _dispatch_request(req: dict[str, Any], repo: str) -> dict[str, Any] | None:
    method = str(req.get("method") or "")
    if "id" not in req or method.startswith("notifications/"):
        return None
    params = req.get("params") if isinstance(req.get("params"), dict) else {}
    handlers = {
        "initialize": lambda: _initialize_result(params), "ping": lambda: {},
        "tools/list": lambda: {"tools": _TOOLS}, "tools/call": lambda: _call_tool(params, repo),
    }
    if method in handlers:
        return {"jsonrpc": "2.0", "id": req["id"], "result": handlers[method]()}
    return {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve_stdio(stdin=None, stdout=None, repo: str | None = None) -> int:
    repo = repo or os.environ.get(REPO_ENV) or os.getcwd()
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        response = _dispatch_request(json.loads(line), repo)
        if response is not None:
            out_stream.write(json.dumps(response) + "\n")
            out_stream.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve_stdio())
