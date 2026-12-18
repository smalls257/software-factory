"""A stdio MCP server that exits before our first write reports its stderr, not a bare broken pipe."""
import pytest

from src.mcp_client import McpDiscoveryError, _stdio_write


class _DeadPipeProc:
    """A server that exited before our first write: drain fails, stderr holds the cause."""

    class _Stdin:
        def write(self, _data): pass
        async def drain(self): raise ConnectionResetError("Connection lost")

    class _Stderr:
        async def read(self): return b"boom on stderr"

    stdin, stderr = _Stdin(), _Stderr()


@pytest.mark.asyncio
async def test_a_write_to_an_already_exited_server_reports_its_stderr():
    with pytest.raises(McpDiscoveryError, match="boom on stderr"):
        await _stdio_write(_DeadPipeProc(), {"id": 1}, "crash-srv")
