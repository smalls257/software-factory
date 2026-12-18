"""F-10: the worker must not call the host bridge with a guessable token."""
import httpx
import pytest

from factory.agents.backends import cli


@pytest.mark.parametrize("token", ["", "local-dev-bridge"])
def test_no_request_is_made_without_a_per_install_token(monkeypatch, token):
    def forbidden(*args, **kwargs):
        raise AssertionError("bridge was called without a real token")

    monkeypatch.setattr(httpx, "stream", forbidden)
    result = cli._invoke_local_bridge("http://bridge.invalid", token, {}, None, 5)
    assert result.returncode == 1
    assert "HOST_CLI_BRIDGE_TOKEN" in result.raw_stderr
