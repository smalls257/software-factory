#!/usr/bin/env python3
"""Warm the pi-mcp-adapter metadata cache from mcp.json server definitions.

pi-mcp-adapter stores tool schemas in ~/.pi/agent/mcp-cache.json so it can
register direct tools before connecting to any server.  In fresh containers
this cache is empty, so no direct tools are available on the first turn.

This script reads ~/.pi/mcp.json, starts each stdio MCP server, fetches its
tool list, and writes the cache.  It must be run before `pi` starts so the
direct-tools registration in index.ts picks it up.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path


MCP_JSON_PATH = Path.home() / ".pi" / "mcp.json"
CACHE_PATH = Path.home() / ".pi" / "agent" / "mcp-cache.json"
CACHE_VERSION = 1
TIMEOUT_SECS = 10


_UNDEFINED = object()  # sentinel — represents JavaScript's `undefined`


def stable_stringify(value: object) -> str:
    """Replicate pi-mcp-adapter's stableStringify (metadata-cache.ts) exactly.

    JavaScript: JSON.stringify(undefined) → undefined (not a string); the TS
    code returns the literal "undefined" in that case.  Python's json.dumps(None)
    returns "null", so we use a sentinel to distinguish missing keys (undefined)
    from explicit null values.
    """
    if value is _UNDEFINED:
        return "undefined"
    if value is None or not isinstance(value, (dict, list)):
        return json.dumps(value, separators=(",", ":"))
    if isinstance(value, list):
        return "[" + ",".join(stable_stringify(v) for v in value) + "]"
    keys = sorted(value.keys())  # type: ignore[union-attr]
    parts = [f"{json.dumps(k)}:{stable_stringify(value[k])}" for k in keys]  # type: ignore[index]
    return "{" + ",".join(parts) + "}"


def compute_server_hash(definition: dict) -> str:
    """Match computeServerHash in metadata-cache.ts (pi-mcp-adapter ≥ 2.4.0) exactly.

    Missing keys in the JS object are `undefined`, not `null`.  Use _UNDEFINED
    sentinel so stable_stringify emits "undefined" for them, matching JS output.
    v2.4.0 added 'excludeTools' to the identity — keep this in sync with the
    pinned pi-mcp-adapter version in docker/Dockerfile.
    """
    identity = {
        "command": definition.get("command", _UNDEFINED),
        "args": definition.get("args", _UNDEFINED),
        "env": definition.get("env", _UNDEFINED),
        "cwd": definition.get("cwd", _UNDEFINED),
        "url": definition.get("url", _UNDEFINED),
        "headers": definition.get("headers", _UNDEFINED),
        "auth": definition.get("auth", _UNDEFINED),
        "bearerToken": definition.get("bearerToken", _UNDEFINED),
        "bearerTokenEnv": definition.get("bearerTokenEnv", _UNDEFINED),
        "exposeResources": definition.get("exposeResources", _UNDEFINED),
        "excludeTools": definition.get("excludeTools", _UNDEFINED),
    }
    normalized = stable_stringify(identity)
    return hashlib.sha256(normalized.encode()).hexdigest()


def query_tools(name: str, definition: dict) -> list[dict]:
    """Spawn the stdio MCP server and retrieve its tool list.

    HTTP/SSE servers embed their tool schemas in the MCP JSON definition —
    use those directly instead of spawning a process, which would block
    for the full TIMEOUT_SECS before failing.
    """
    if definition.get("transport") in ("http", "sse"):
        return [
            {"name": t["name"], "description": t.get("description", ""), "inputSchema": t.get("inputSchema", {})}
            for t in definition.get("tools", [])
            if t.get("name")
        ]

    cmd = definition.get("command", "python")
    args = definition.get("args", [])
    extra_env = definition.get("env") or {}
    env = {**os.environ, **extra_env}

    try:
        proc = subprocess.Popen(
            [cmd, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=sys.stderr,
            env=env,
        )
    except (FileNotFoundError, PermissionError) as exc:
        print(f"  [warn] could not start '{name}': {exc}", file=sys.stderr)
        return []

    init_req = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "warm_mcp_cache", "version": "0.1"},
        },
    })
    list_req = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    try:
        proc.stdin.write((init_req + "\n").encode())  # type: ignore[union-attr]
        proc.stdin.write((list_req + "\n").encode())  # type: ignore[union-attr]
        proc.stdin.flush()  # type: ignore[union-attr]
    except OSError:
        proc.kill()
        return []

    tools: list[dict] = []
    deadline = time.monotonic() + TIMEOUT_SECS
    while time.monotonic() < deadline:
        line = proc.stdout.readline()  # type: ignore[union-attr]
        if not line:
            break
        try:
            response = json.loads(line.decode().strip())
        except json.JSONDecodeError:
            continue
        if response.get("id") == 2 and "result" in response:
            tools = response["result"].get("tools", [])
            break

    try:
        proc.terminate()
        proc.wait(timeout=2)
    except Exception:
        proc.kill()

    return tools


def _paths_from_args(argv: list[str]) -> tuple[Path, Path]:
    # A run stages its submit server into the project's mcp.json after the image's boot-time warm-up,
    # so the run must be able to point this script at that file and at the cache its agent reads.
    parser = argparse.ArgumentParser()
    parser.add_argument("--mcp-json", type=Path, default=MCP_JSON_PATH)
    parser.add_argument("--cache", type=Path, default=CACHE_PATH)
    args = parser.parse_args(argv)
    return args.mcp_json, args.cache


def main(argv: list[str] = ()) -> None:
    mcp_json_path, cache_path = _paths_from_args(list(argv))
    if not mcp_json_path.exists():
        print("No mcp.json — nothing to warm.", file=sys.stderr)
        return

    config = json.loads(mcp_json_path.read_text())
    servers = config.get("mcpServers", {})
    if not servers:
        return

    # Load existing cache to merge rather than overwrite.
    existing: dict = {}
    if cache_path.exists():
        try:
            existing = json.loads(cache_path.read_text()).get("servers", {})
        except (OSError, json.JSONDecodeError) as exc:
            print(f"  [warn] ignoring unreadable cache {cache_path}: {exc}", file=sys.stderr)

    cache_servers: dict = dict(existing)
    broken: list[str] = []

    for server_name, definition in servers.items():
        print(f"Warming cache for '{server_name}'...", file=sys.stderr)
        tools = query_tools(server_name, definition)
        if not tools and definition.get("transport") not in ("http", "sse"):
            broken.append(server_name)
        config_hash = compute_server_hash(definition)
        cache_servers[server_name] = {
            "configHash": config_hash,
            "tools": [
                {
                    "name": t["name"],
                    "description": t.get("description"),
                    "inputSchema": t.get("inputSchema"),
                }
                for t in tools
                if t.get("name")
            ],
            "resources": [],
            "cachedAt": int(time.time() * 1000),
        }
        print(f"  cached {len(tools)} tool(s)", file=sys.stderr)

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({"version": CACHE_VERSION, "servers": cache_servers}, indent=2))
    print("mcp-cache.json written.", file=sys.stderr)
    if broken:
        # An agent missing its tools still chats, and only looks like it ignores its instructions.
        sys.exit(f"tool servers offered no tools: {', '.join(broken)}")


if __name__ == "__main__":
    main(sys.argv[1:])
