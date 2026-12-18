from __future__ import annotations

from src.models import (
    CatalogNode, FieldType, McpServer, McpTransport,
    NodeType, StateFieldDef, ToolDef,
)


def test_state_field_def_defaults():
    field = StateFieldDef(name="pr_risk_score", field_type=FieldType.NUMBER)
    assert field.name == "pr_risk_score"
    assert field.field_type == FieldType.NUMBER
    assert field.description == ""
    assert field.constraints == {}
    assert field.default_value is None
    assert field.is_active is True
    assert field.id


def test_state_field_def_with_constraints():
    field = StateFieldDef(
        name="pr_risk_score",
        field_type=FieldType.NUMBER,
        description="Risk score 0-1",
        constraints={"min": 0, "max": 1},
        default_value=0.0,
    )
    assert field.constraints == {"min": 0, "max": 1}
    assert field.default_value == 0.0


def test_mcp_transport_values():
    assert McpTransport.STDIO == "stdio"
    assert McpTransport.SSE == "sse"
    assert McpTransport.STREAMABLE_HTTP == "streamable_http"


def test_mcp_server_defaults():
    server = McpServer(name="output_tools", transport=McpTransport.STDIO)
    assert server.name == "output_tools"
    assert server.transport == McpTransport.STDIO
    assert server.command is None
    assert server.args == []
    assert server.env_vars == {}
    assert server.url is None
    assert server.headers == {}
    assert server.is_system is False
    assert server.default_permissions == {}
    assert server.is_active is True
    assert server.id


def test_mcp_server_stdio_config():
    server = McpServer(
        name="code_tools",
        transport=McpTransport.STDIO,
        command="python",
        args=["-m", "factory.mcp_servers.code_tools"],
        env_vars={"WORKSPACE": "/tmp"},
        is_system=True,
    )
    assert server.command == "python"
    assert server.args == ["-m", "factory.mcp_servers.code_tools"]
    assert server.is_system is True


def test_mcp_server_http_config():
    server = McpServer(
        name="custom_server",
        transport=McpTransport.STREAMABLE_HTTP,
        url="https://mcp.example.com/v1",
        headers={"Authorization": "Bearer tok"},
    )
    assert server.url == "https://mcp.example.com/v1"
    assert server.headers["Authorization"] == "Bearer tok"


def test_tool_def_has_server_id():
    tool = ToolDef(name="submit_review", server_id="abc-123")
    assert tool.server_id == "abc-123"
    assert tool.input_schema is None
    assert tool.permission_schema == {}


def test_catalog_node_has_empty_summary_and_no_source_by_default():
    node = CatalogNode(name="commit", node_type=NodeType.ACTION)
    assert node.operation_summary == ""
    assert node.source_code is None


def test_catalog_node_carries_no_model_prompt_or_tool_binding():
    node = CatalogNode(name="commit", node_type=NodeType.ACTION)
    assert {"defaults", "tool_assignments"}.isdisjoint(node.model_dump())
