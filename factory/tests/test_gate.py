"""check_dotnet through the real sandbox adapter: the node wires state to the pure check.

The per-outcome logic is covered in tests/nodes/test_check_dotnet.py over a fake exec; this
file only proves `check_dotnet_node` reaches the sandbox runner and maps its answers.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from factory.nodes import check_dotnet
from factory.nodes.deploy_smoke import SmokeOutcome

_PATCH_RUN = "factory.checks.sandbox_exec.run_in_sandbox"
_NO_SMOKE = SmokeOutcome(ok=True, detail="no Dockerfile", skipped=True)


def _proc(returncode: int, stdout: str = "", stderr: str = "") -> MagicMock:
    proc = MagicMock()
    proc.returncode, proc.stdout, proc.stderr = returncode, stdout, stderr
    return proc


def _sandbox_answering(test_output: str, build_exit: int = 0):
    def answer(command, cwd, container_id, timeout):
        joined = " ".join(command)
        if "ls *.sln" in joined:
            return _proc(0, "App.csproj\n")
        if command[-3:] == ["dotnet", "build", "--no-restore"]:
            return _proc(build_exit, stderr="CS0001: compile error" if build_exit else "")
        if command[-3:] == ["dotnet", "test", "--no-build"]:
            return _proc(0, test_output)
        return _proc(0)
    return answer


def _run_node(base_state, sandbox):
    with patch(_PATCH_RUN, side_effect=sandbox), \
         patch.object(check_dotnet, "run_deploy_smoke", return_value=_NO_SMOKE):
        return check_dotnet.check_dotnet_node(base_state)


def test_green_build_and_tests_pass_and_write_the_summary(base_state):
    out = _run_node(base_state, _sandbox_answering("Passed!  - Failed: 0, Passed: 3, Skipped: 0, Total: 3\n"))
    assert (out["check_outcome"], out["gate_passed"], out["error"]) == ("passed", True, None)
    assert out["test_summary"] == "3 tests passed"


def test_a_compile_error_fails_the_check_with_the_build_step_named(base_state):
    out = _run_node(base_state, _sandbox_answering("", build_exit=1))
    assert out["check_outcome"] == "failed"
    assert out["check_report"]["steps"][-1]["name"] == "build"


def test_a_missing_workspace_is_could_not_run_not_a_failure(base_state):
    out = _run_node(base_state, MagicMock(side_effect=FileNotFoundError("/no/such/workspace")))
    assert (out["check_outcome"], out["gate_passed"], out["error_category"]) == ("could_not_run", False, "infra")


def test_every_command_runs_in_the_state_workspace(base_state):
    with patch(_PATCH_RUN, side_effect=_sandbox_answering("Passed!  - Failed: 0, Passed: 1\n")) as run, \
         patch.object(check_dotnet, "run_deploy_smoke", return_value=_NO_SMOKE):
        check_dotnet.check_dotnet_node(base_state)
    assert {call.args[1] for call in run.call_args_list} == {base_state["workspace"]}
