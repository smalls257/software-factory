"""Violation prevented: Leaky Narrative — MCP configs in pins carry refs; the staged JSON carries values."""
import json

import pytest

from factory.cycle_provider_env import NonRetryableCycleError
from factory.runtime_artifacts import inject_mcp_env
from factory.secrets.mapping_source import MappingSecretSource

SERVERS = {"docs": {"type": "http", "url": "http://m/", "headers": {"Authorization": "secret://docs_token"},
                    "env": {"DOCS_API_KEY": "secret://docs_token", "MODE": "ro"}}}


@pytest.fixture(autouse=True)
def worker_store(monkeypatch):
    monkeypatch.setattr("factory.secrets.chain._worker_source", MappingSecretSource({"docs_token": "tok-value"}, kind="env"))


def test_mcp_header_ref_resolved_in_json():
    staged = json.loads(inject_mcp_env({}, SERVERS)["FACTORY_MCP_SERVERS_JSON"])
    assert staged["docs"]["headers"] == {"Authorization": "tok-value"}
    assert staged["docs"]["env"] == {"DOCS_API_KEY": "tok-value", "MODE": "ro"}
    assert staged["docs"]["url"] == "http://m/"


def test_the_callers_servers_are_not_mutated():
    inject_mcp_env({}, SERVERS)
    assert SERVERS["docs"]["headers"]["Authorization"] == "secret://docs_token"


def test_a_missing_mcp_secret_names_the_server():
    servers = {"x": {"headers": {"Authorization": "secret://absent"}}}
    with pytest.raises(NonRetryableCycleError, match="mcp:x"):
        inject_mcp_env({}, servers)
