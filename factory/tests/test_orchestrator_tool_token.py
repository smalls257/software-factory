"""Helper containers hold a read-only tool token, not the machine key (Sensor: the credential in
`docker inspect` must open reads only), and the tool servers must present it."""

from factory import _orchestrator_auth
from factory.mcp_servers.helper_tools import read_tools


def test_tool_token_is_sent_when_no_machine_key(monkeypatch):
    monkeypatch.delenv("ORCHESTRATOR_API_KEY", raising=False)
    monkeypatch.setenv("ORCHESTRATOR_TOOL_TOKEN", "123.abc")
    assert _orchestrator_auth.auth_headers() == {"X-Tool-Token": "123.abc"}


def test_machine_key_wins_when_both_present(monkeypatch):
    monkeypatch.setenv("ORCHESTRATOR_API_KEY", "machine")
    monkeypatch.setenv("ORCHESTRATOR_TOOL_TOKEN", "123.abc")
    assert _orchestrator_auth.auth_headers() == {"X-Api-Key": "machine"}


def test_helper_read_tools_use_the_shared_header_source():
    assert read_tools.auth_headers is _orchestrator_auth.auth_headers
