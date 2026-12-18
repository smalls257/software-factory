"""neutral_agent_contract and its wiring: a registry agent's submit tool advertises its real fields."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from factory.engines import neutral_agent_contract
from factory.engines.launch import launch_plan
from factory.engines.pi_launch import ENGINE_TOOLS_EXTENSION
from factory.engines.node_launch import LaunchRefusedError
from factory.tests._engine_toolchains import BASH_BOUNDS, PI_TOOLCHAIN, RUN_TOOLCHAINS
from factory.generic_agent_setup import prepare_generic_agent
from factory.result import Err, Ok
from factory.tests._pinned_provider_stubs import LOCAL_PROVIDER

FIXTURES = Path(__file__).parent / "fixtures" / "engine_contract"
SUBMIT_SERVER = Path(__file__).resolve().parents[1] / "mcp_servers" / "role_submit_mcp.py"
CODER_REQUIRED = ["status", "summary", "files_changed"]


def _legacy(name: str) -> dict:
    return json.loads((FIXTURES / "legacy_agents" / f"{name}.json").read_text())


def _coder_schema() -> dict:
    match neutral_agent_contract(_legacy("coder")):
        case Ok(contract):
            return contract.output.schema
    raise AssertionError("coder legacy agent must normalize")


def test_coder_legacy_agent_yields_the_typebox_fields():
    schema = _coder_schema()
    assert {"status", "summary", "files_changed", "blocker"} <= set(schema["properties"])
    assert schema["required"] == CODER_REQUIRED


@pytest.mark.parametrize("name", ["coder", "test_writer", "pull_request_reviewer", "ticket_triager"])
def test_every_shipped_legacy_agent_normalizes_with_a_schema(name):
    match neutral_agent_contract(_legacy(name)):
        case Ok(contract):
            assert contract.output.schema["required"]
        case Err(error):
            pytest.fail(error)


def test_an_inline_schema_wins_over_the_legacy_table():
    config = _legacy("coder")
    config["output_contract"]["schema"] = {"type": "object", "required": ["x"], "properties": {"x": {}}}
    match neutral_agent_contract(config):
        case Ok(contract):
            assert contract.output.schema["required"] == ["x"]


def test_a_custom_pi_extension_is_a_contract_with_no_schema_to_advertise():
    config = {**_legacy("coder"), "skills": {"pi_extension": "extensions/mine.ts"}}
    match neutral_agent_contract(config):
        case Ok(contract):
            assert contract.pi_extension == "extensions/mine.ts" and contract.output.schema is None
        case Err(error):
            pytest.fail(f"pi must still be able to launch a custom extension: {error}")


def _setup(config: dict, tmp_path, env: dict | None = None):
    env = env or {"FACTORY_ENGINE": "pi", "PI_BASE_URL": "http://x/v1", "OPENAI_API_KEY": "k", "PI_MODEL": "m"}
    full = {"node_name": "coder", "task_prompt_template": "t", "model": "m", "provider_id": LOCAL_PROVIDER["id"],
            "resolved_provider": LOCAL_PROVIDER, **config}
    return prepare_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, full, env)


def test_prepare_generic_agent_advertises_the_real_coder_schema(tmp_path):
    legacy = _legacy("coder")
    setup = _setup({"skills": legacy["skills"], "output_contract": legacy["output_contract"]}, tmp_path)
    assert set(setup.submit_schema["properties"]) == {"status", "summary", "files_changed", "blocker"}
    assert setup.submit_schema["required"] == CODER_REQUIRED


def test_the_validator_enforces_the_required_fields(tmp_path):
    from pydantic import ValidationError
    legacy = _legacy("coder")
    setup = _setup({"skills": legacy["skills"], "output_contract": legacy["output_contract"]}, tmp_path)
    with pytest.raises(ValidationError):
        setup.schema.model_validate({"status": "done"})
    assert setup.schema.model_validate({"status": "done", "summary": "s", "files_changed": []})


_CUSTOM = {"skills": {"pi_extension": "extensions/mine.ts"},
           "output_contract": {"submit_tool": "submit_x", "output_file": ".pi-output/x.json"}}


_LEGACY_AGENTS = ("coder", "test_writer", "pull_request_reviewer", "ticket_triager")


@pytest.mark.parametrize("name", _LEGACY_AGENTS)
def test_a_legacy_agent_normalizes_to_a_neutral_contract(name):
    match neutral_agent_contract(_legacy(name)):
        case Ok(contract):
            assert contract.pi_extension is None, "the extension file is deleted; its key is only a schema lookup"
            assert contract.output.schema is not None
        case Err(error):
            pytest.fail(error)


@pytest.mark.parametrize("name", _LEGACY_AGENTS)
def test_a_legacy_agent_launches_on_pi_through_the_shared_submit_server_with_no_deleted_file(name, tmp_path):
    legacy = _legacy(name)
    setup = _setup({"skills": legacy["skills"], "output_contract": legacy["output_contract"]}, tmp_path)

    submit_tool = legacy["output_contract"]["submit_tool"]
    allowed = setup.extra_flags[setup.extra_flags.index("--tools") + 1].split(",")
    assert setup.submit_tool == submit_tool and submit_tool in allowed and "mcp" not in allowed
    assert setup.mcp_submit is not None and setup.mcp_submit.submit_tool == submit_tool
    assert not [flag for flag in setup.extra_flags if re.search(r"extensions/src/(coder|test_writer|reviewer|ticket_triager)", flag)]
    # Discovery off, the adapter named: a live pi run that relied on discovery offered no submit tool.
    assert setup.extra_flags[0] == "--no-extensions" and "/sbx/npm/mcp-adapter/index.ts" in setup.extra_flags
    assert {key: setup.node_env[key] for key in BASH_BOUNDS} == BASH_BOUNDS


def test_the_coder_gets_bounded_bash_from_the_shared_extension():
    legacy = _legacy("coder")
    assert "bash" in legacy["skills"]["pi_tools"]
    flags = _setup_flags(legacy)

    assert flags[flags.index("-e") + 1].endswith(ENGINE_TOOLS_EXTENSION)


def _setup_flags(legacy: dict) -> list[str]:
    match neutral_agent_contract(legacy):
        case Ok(contract):
            return list(launch_plan(contract, "pi", PI_TOOLCHAIN).value.args)
    raise AssertionError("legacy agent must normalize")


def test_a_custom_extension_still_prepares_on_pi_and_loads_the_extension(tmp_path):
    setup = _setup(_CUSTOM, tmp_path)
    assert any(flag.endswith("extensions/mine.ts") for flag in setup.extra_flags)
    assert setup.submit_tool == "submit_x"


def test_a_custom_extension_is_refused_on_cli_instead_of_dropping_its_contract(tmp_path):
    cli_env = {"FACTORY_ENGINE": "cli", "FACTORY_ENGINE_BIN": "cli-stub-bin"}
    with pytest.raises(LaunchRefusedError, match="agent_contract_not_neutral"):
        _setup(_CUSTOM, tmp_path, env=cli_env)


def _rpc(proc, request_id: int, method: str, params: dict) -> dict:
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}) + "\n")
    proc.stdin.flush()
    return json.loads(proc.stdout.readline())["result"]


def test_the_real_submit_server_advertises_the_fields_and_accepts_a_valid_report(tmp_path):
    legacy = _legacy("coder")
    setup = _setup({"skills": legacy["skills"], "output_contract": legacy["output_contract"]}, tmp_path)
    out_file = tmp_path / "out.json"
    argv = [sys.executable, str(SUBMIT_SERVER), "--tool-name", "submit_coder_report",
            "--schema-json", json.dumps(setup.submit_schema), "--output-file", str(out_file)]
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        advertised = _rpc(proc, 1, "tools/list", {})["tools"][0]["inputSchema"]
        report = {"status": "done", "summary": "ok", "files_changed": ["a.py"]}
        accepted = _rpc(proc, 2, "tools/call", {"name": "submit_coder_report", "arguments": report})
        proc.stdin.close()
    assert {"status", "summary", "files_changed"} <= set(advertised["properties"])
    assert not accepted["isError"] and json.loads(out_file.read_text()) == report
