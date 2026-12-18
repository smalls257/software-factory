"""C10: script nodes run inside the sandbox through the exec port, never on the worker host."""
from __future__ import annotations

import asyncio
import json
import subprocess

import pytest

import factory.node_executor as ne
import factory.script_node as sn


class StubSandbox:
    """Real-shaped exec port: records writes, returns a scripted result for the script run."""

    def __init__(self, stdout="", stderr="", returncode=0):
        self.files: dict[str, str] = {}
        self.execs: list[dict] = []
        self.script_result = (returncode, stdout, stderr)

    def write(self, container_id, path, content):
        self.files[path] = content

    def exec(self, container_id, cmd, cwd="/", timeout=None):
        self.execs.append({"container": container_id, "cmd": cmd, "cwd": cwd, "timeout": timeout})
        if cmd[0] == "rm":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        code, out, err = self.script_result
        return subprocess.CompletedProcess(cmd, code, out, err)


@pytest.fixture
def sandbox(monkeypatch):
    stub = StubSandbox(stdout='{"x": 1}')
    monkeypatch.setattr(sn, "write_sandbox_file", stub.write)
    monkeypatch.setattr(sn, "exec_in_sandbox", stub.exec)
    return stub


CONFIG = {"node_name": "calc", "node_type": "action", "runtime": "python", "source_code": "print('{}')"}


def run(config=CONFIG, container_id="c1", state=None):
    return asyncio.run(sn.run_script_node(state or {"task": "t"}, config, container_id=container_id))


def test_stdout_json_object_is_the_state_patch(sandbox):
    assert run() == {"x": 1}


def test_state_goes_in_as_json_and_source_is_written_inside_the_sandbox(sandbox):
    run(state={"task": "hello"})
    written = {path.rsplit("/", 1)[1]: body for path, body in sandbox.files.items()}
    assert json.loads(written["state.json"]) == {"task": "hello"}
    assert written["node.src"] == CONFIG["source_code"]
    assert sandbox.execs[0]["container"] == "c1" and sandbox.execs[0]["timeout"] == 600


def test_workdir_is_removed_even_after_failure(sandbox):
    sandbox.script_result = (1, "", "bad")
    run()
    assert sandbox.execs[-1]["cmd"][:2] == ["rm", "-rf"]


def test_nonzero_exit_returns_error_with_stderr_tail(sandbox):
    sandbox.script_result = (2, "", "x" * 5000 + "Traceback END")
    patch = run()
    assert set(patch) == {"error"} and patch["error"].endswith("Traceback END") and len(patch["error"]) < 2300


def test_timeout_exit_124_is_an_error(sandbox):
    sandbox.script_result = (124, "", "timed out")
    assert "error" in run()


def test_no_container_is_an_error_and_nothing_runs(sandbox):
    assert "sandbox" in run(container_id=None)["error"]
    assert sandbox.execs == [] and sandbox.files == {}


@pytest.mark.parametrize("stdout", ["not json", "[1, 2]", ""])
def test_stdout_that_is_not_a_json_object_is_an_error(sandbox, stdout):
    sandbox.script_result = (0, stdout, "")
    assert "error" in run()


def test_unsupported_runtime_is_an_error(sandbox):
    assert "unsupported runtime" in run({**CONFIG, "runtime": "cobol"})["error"]


def test_run_cycle_node_dispatches_script_nodes_with_the_run_container(sandbox, monkeypatch):
    monkeypatch.setattr("factory.output_buffer.requests.post", lambda *a, **k: None)
    out = asyncio.run(ne.run_cycle_node({"task": "t", "container_id": "c9"}, run_id="r", node_config=CONFIG))
    assert out.patch == {"x": 1} and sandbox.execs[0]["container"] == "c9"


def test_function_ref_wins_over_script_fields():
    assert not sn.is_script_node({**CONFIG, "function_ref": "a.b"})
