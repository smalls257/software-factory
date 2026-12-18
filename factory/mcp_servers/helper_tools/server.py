"""MCP server entry point — registers read-only helper tools."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("helper")

from . import read_tools  # noqa: E402

read_tools.register(mcp)
