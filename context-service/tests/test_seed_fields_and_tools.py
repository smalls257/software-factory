from __future__ import annotations

from src.models import FieldType, McpServer, StateFieldDef, ToolDef
from src.seed_catalog import SEED_STATE_FIELDS, SEED_TOOLS, SEED_MCP_SERVERS


def test_seed_fields_have_required_keys():
    for field in SEED_STATE_FIELDS:
        assert "name" in field
        assert "field_type" in field
        assert "description" in field
        StateFieldDef(**field)


def test_seed_fields_have_unique_names():
    names = [f["name"] for f in SEED_STATE_FIELDS]
    assert len(names) == len(set(names))


def test_seed_mcp_servers_have_required_keys():
    for server in SEED_MCP_SERVERS:
        assert "name" in server
        assert "transport" in server
        McpServer(**server)


def test_seed_mcp_servers_have_unique_names():
    names = [s["name"] for s in SEED_MCP_SERVERS]
    assert len(names) == len(set(names))


def test_seed_tools_reference_known_server():
    server_names = {s["name"] for s in SEED_MCP_SERVERS}
    for tool in SEED_TOOLS:
        assert "server" in tool, f"Tool '{tool['name']}' missing server reference"
        assert tool["server"] in server_names, f"Tool '{tool['name']}' references unknown server '{tool['server']}'"


def test_seed_tools_have_unique_names():
    names = [t["name"] for t in SEED_TOOLS]
    assert len(names) == len(set(names))
