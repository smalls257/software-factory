"""Entry point: python -m factory.mcp_servers.helper_tools"""

from factory.mcp_servers.helper_tools.server import mcp

if __name__ == "__main__":
    mcp.run(transport="stdio")
