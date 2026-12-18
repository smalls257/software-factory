"""One staging function serves both engines: schema from the contract, never from the engine."""

from __future__ import annotations

import json

import pytest

from factory.engines import submit_server_config
from factory.engines.submit_staging import SUBMIT_SERVER_SOURCE, refuse_submit_contract, stage_submit_server
from factory.engines.types import AgentContract, EngineToolchain, OutputContract
from factory.result import Err, Ok

TOOLCHAIN = EngineToolchain(version="1", home="/sbx/home", artifact_root="/sbx/home/.factory-artifacts")
SCHEMA = {"type": "object", "required": ["status"], "properties": {"status": {"type": "string"}}}


def _output(**overrides) -> OutputContract:
    fields = {"submit_tool": "submit_x", "output_file": "/w/out.json", "description": "Say what happened.", "schema": SCHEMA}
    return OutputContract(**{**fields, **overrides})


def test_the_server_entry_carries_the_contract_schema_name_description_and_file():
    config = submit_server_config(AgentContract("a", (), _output()), TOOLCHAIN)
    env = config["server"]["env"]
    assert json.loads(env["FACTORY_SUBMIT_SCHEMA_JSON"])["properties"] == SCHEMA["properties"]
    assert (env["FACTORY_SUBMIT_TOOL_NAME"], env["FACTORY_OUTPUT_FILE"]) == ("submit_x", "/w/out.json")
    assert env["FACTORY_SUBMIT_DESCRIPTION"] == "Say what happened."
    assert config["script_path"].startswith("/sbx/home/") and config["server"]["args"] == [config["script_path"]]


def test_two_roles_sharing_a_home_get_different_script_paths():
    one = submit_server_config(AgentContract("a", (), _output()), TOOLCHAIN)["script_path"]
    two = submit_server_config(AgentContract("b", (), _output(output_file="/w/other.json")), TOOLCHAIN)["script_path"]
    assert one != two


def test_staging_writes_the_server_source_through_the_callers_writer():
    written: dict[str, str] = {}
    match stage_submit_server(_output(), TOOLCHAIN, written.__setitem__, local_python="/usr/bin/py"):
        case Ok(staged):
            assert written == {staged.script_path: SUBMIT_SERVER_SOURCE.read_text(encoding="utf-8")}
            assert staged.server["command"] == "/usr/bin/py"
        case Err(error):
            pytest.fail(error)


@pytest.mark.parametrize("output, fragment", [
    (None, "no submit tool"),
    (_output(schema=None), "no declared fields"),
    (_output(schema={"type": "object", "properties": {}}), "no declared fields"),
    (_output(schema={"type": "object", "properties": {"x": {"type": "string", "pattern": "a"}}}), "$.x: pattern"),
])
def test_a_contract_the_server_cannot_enforce_is_refused_before_anything_is_written(output, fragment):
    written: dict[str, str] = {}
    match stage_submit_server(output, TOOLCHAIN, written.__setitem__):
        case Err(error):
            assert fragment in error and not written
        case Ok(_):
            pytest.fail("expected a refusal")


def test_every_shipped_legacy_schema_is_enforceable():
    from factory.engines import neutral_agent_contract
    from factory.tests.test_neutral_agent_contract import _legacy
    for name in ("coder", "test_writer", "pull_request_reviewer", "ticket_triager"):
        match neutral_agent_contract(_legacy(name)):
            case Ok(contract):
                assert isinstance(refuse_submit_contract(contract.output), Ok), name
            case Err(error):
                pytest.fail(error)
