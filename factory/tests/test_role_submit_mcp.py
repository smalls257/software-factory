"""The submit server's contract (design 4.4), driven over real stdio JSON-RPC like an engine would."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1] / "mcp_servers" / "role_submit_mcp.py"
SCHEMA = {
    "type": "object", "required": ["status", "summary"],
    "properties": {
        "status": {"enum": ["done", "blocked"]}, "summary": {"type": "string", "maxLength": 10},
        "files": {"type": "array", "items": {"type": "string"}},
        "blocker": {"anyOf": [{"type": "string"}, {"type": "null"}]},
    },
}


class _Server:
    def __init__(self, tmp_path: Path, schema=SCHEMA, **extra_env: str):
        self.out = tmp_path / "out.json"
        env = {"FACTORY_SUBMIT_TOOL_NAME": "submit_x", "FACTORY_SUBMIT_SCHEMA_JSON": json.dumps(schema),
               "FACTORY_OUTPUT_FILE": str(self.out), **extra_env}
        self.proc = subprocess.Popen([sys.executable, str(SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, env=env)
        self._id = 0

    def rpc(self, method: str, params: dict) -> dict:
        self._id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())["result"]

    def submit(self, arguments: dict) -> dict:
        return self.rpc("tools/call", {"name": "submit_x", "arguments": arguments})

    def close(self) -> None:
        self.proc.stdin.close()
        self.proc.wait(timeout=5)


@pytest.fixture
def server(tmp_path):
    started = _Server(tmp_path)
    yield started
    started.close()


def test_a_valid_report_is_written_and_a_second_one_is_rejected_keeping_the_first(server):
    first = {"status": "done", "summary": "first"}
    assert not server.submit(first)["isError"]
    second = server.submit({"status": "blocked", "summary": "second"})
    assert second["isError"] and "already submitted" in second["content"][0]["text"]
    assert json.loads(server.out.read_text()) == first


@pytest.mark.parametrize("report, fragment", [
    ({"status": "done"}, "summary"),
    ({"status": "maybe", "summary": "x"}, "status"),
    ({"status": "done", "summary": "far too long for the limit"}, "summary"),
    ({"status": "done", "summary": "x", "files": ["a", 3]}, "files[1]"),
    ({"status": "done", "summary": 4}, "summary"),
    ({"status": "done", "summary": "x", "blocker": 7}, "blocker"),
])
def test_an_invalid_report_names_the_field_and_writes_nothing(server, report, fragment):
    answer = server.submit(report)
    assert answer["isError"] and fragment in answer["content"][0]["text"]
    assert not server.out.exists()


def test_a_rejected_report_does_not_use_up_the_one_submit(server):
    assert server.submit({"status": "nope", "summary": "x"})["isError"]
    assert not server.submit({"status": "done", "summary": "x"})["isError"]


def test_nullable_union_accepts_null_and_a_string(server):
    assert not server.submit({"status": "done", "summary": "x", "blocker": None})["isError"]


def test_the_description_is_passed_through_to_the_tool_listing(tmp_path):
    described = _Server(tmp_path, FACTORY_SUBMIT_DESCRIPTION="Report what you changed.")
    try:
        tool = described.rpc("tools/list", {})["tools"][0]
    finally:
        described.close()
    assert tool["name"] == "submit_x" and tool["description"] == "Report what you changed."
    assert set(tool["inputSchema"]["properties"]) == set(SCHEMA["properties"])


def test_an_unsupported_keyword_stops_the_server_and_names_it(tmp_path):
    refused = _Server(tmp_path, schema={"type": "object", "properties": {"x": {"type": "string", "pattern": "^a"}}})
    assert refused.proc.wait(timeout=5) == 2
    assert "$.x: pattern" in refused.proc.stderr.read()


def test_an_empty_schema_text_refuses_to_start_instead_of_advertising_nothing():
    empty = subprocess.run([sys.executable, str(SERVER)], input="", text=True, capture_output=True,
                           env={"FACTORY_SUBMIT_TOOL_NAME": "t", "FACTORY_SUBMIT_SCHEMA_JSON": ""})
    assert empty.returncode == 2 and "FACTORY_SUBMIT_SCHEMA_JSON" in empty.stderr


def _imported_modules(source: str) -> set[str]:
    nodes = ast.walk(ast.parse(source))
    plain = {alias.name.split(".")[0] for n in nodes if isinstance(n, ast.Import) for alias in n.names}
    return plain | {n.module.split(".")[0] for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ImportFrom) and n.module}


def test_the_server_imports_only_the_standard_library():
    """It is copied into sandboxes that have no factory package and no third-party installs."""
    foreign = _imported_modules(SERVER.read_text()) - set(sys.stdlib_module_names) - {"__future__"}
    assert not foreign, foreign
