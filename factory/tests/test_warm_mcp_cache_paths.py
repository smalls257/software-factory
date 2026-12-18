"""The warm-up script can be pointed at a run's own mcp.json and cache, not only the boot-time pair."""

from __future__ import annotations

import json

from factory.docker import warm_mcp_cache

SERVER_ENTRY = {"command": "unused", "transport": "http", "tools": [{"name": "t", "inputSchema": {"type": "object"}}]}


def test_main_reads_and_writes_the_paths_it_is_given(tmp_path):
    mcp_json, cache = tmp_path / "p" / "mcp.json", tmp_path / "c" / "mcp-cache.json"
    mcp_json.parent.mkdir()
    mcp_json.write_text(json.dumps({"mcpServers": {"s": SERVER_ENTRY}}))
    warm_mcp_cache.main(["--mcp-json", str(mcp_json), "--cache", str(cache)])
    assert [t["name"] for t in json.loads(cache.read_text())["servers"]["s"]["tools"]] == ["t"]
