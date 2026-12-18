from types import SimpleNamespace

import pytest

from factory.checks import sandbox_exec_for


@pytest.fixture(autouse=True)
def run_without_isolation(monkeypatch):
    # The agent user does not exist on a dev host; _MODE is read once at import.
    monkeypatch.setattr("factory.isolation._MODE", "none")


def local_state(workspace):
    return SimpleNamespace(workspace=str(workspace), container_id=None)


def test_real_local_command_exits_zero(tmp_path):
    result = sandbox_exec_for(local_state(tmp_path))(("true",), 30)
    assert result.exit_code == 0


def test_missing_tool_is_exit_127(tmp_path):
    result = sandbox_exec_for(local_state(tmp_path))(("definitely-not-a-tool",), 30)
    assert result.exit_code == 127


def test_timeout_is_reported_as_timed_out(tmp_path):
    result = sandbox_exec_for(local_state(tmp_path))(("sleep", "10"), 1)
    assert (result.exit_code, result.timed_out) == (124, True)


class SudoLikeIsolation:
    """Exits 1 when the tool is missing, as sudo does."""

    def wrap_command(self, cmd):
        return ["sh", "-c", 'command -v "$1" >/dev/null || exit 1; exec "$@"', "sh", *cmd]


def test_missing_tool_is_exit_127_behind_a_sudo_like_wrapper(tmp_path, monkeypatch):
    monkeypatch.setattr("factory.isolation.get_isolation", SudoLikeIsolation)
    result = sandbox_exec_for(local_state(tmp_path))(("definitely-not-a-tool",), 30)
    assert result.exit_code == 127


def test_real_failure_keeps_its_exit_code_behind_a_sudo_like_wrapper(tmp_path, monkeypatch):
    monkeypatch.setattr("factory.isolation.get_isolation", SudoLikeIsolation)
    assert sandbox_exec_for(local_state(tmp_path))(("false",), 30).exit_code == 1


def test_arguments_reach_the_tool_unsplit(tmp_path):
    result = sandbox_exec_for(local_state(tmp_path))(("printf", "%s|", "a b", "$HOME"), 30)
    assert result.stdout == "a b|$HOME|"
