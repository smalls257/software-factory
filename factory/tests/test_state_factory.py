import json

import pytest

from factory.cycle_input import LoopCycleInput
from factory.pipeline_setup import _build_state_from_input
from factory.state_factory import build_branch_name, load_context_file


def test_branch_from_jira_key():
    result = build_branch_name("PROJ-123", "Fix login page", None)
    assert result == "agent/PROJ-123-fix-login-page"


def test_branch_from_jira_key_truncates():
    long_title = "This is a very long title that should be truncated at some point"
    result = build_branch_name("PROJ-123", long_title, None)
    assert result.startswith("agent/PROJ-123-")
    assert len(result) <= 60
    assert len(result) >= 20  # confirm it's not over-truncated


def test_branch_without_jira_key_uses_task_id():
    result = build_branch_name(None, "Fix login", "abc-123")
    assert result.startswith("agent/")
    assert "abc-123" in result


def test_branch_slug_normalizes_special_chars():
    result = build_branch_name("PROJ-1", "Fix: login & auth!", None)
    assert ":" not in result
    assert "&" not in result
    assert "!" not in result


def test_branch_raises_when_no_key_and_no_task_id():
    with pytest.raises(ValueError, match="task_id is required"):
        build_branch_name(None, "Fix login", None)


def test_load_context_file_returns_none_when_path_is_absent():
    assert load_context_file(None) is None


def test_load_context_file_returns_none_when_file_does_not_exist(tmp_path):
    missing_path = str(tmp_path / "never-written.json")
    assert load_context_file(missing_path) is None


def test_load_context_file_returns_data_when_file_is_valid(tmp_path):
    context_path = tmp_path / "context.json"
    context_path.write_text(json.dumps({"skills": ["a"]}))
    assert load_context_file(str(context_path)) == {"skills": ["a"]}


def test_load_context_file_raises_loudly_when_file_is_corrupt(tmp_path):
    context_path = tmp_path / "corrupt.json"
    context_path.write_text("{not valid json")
    with pytest.raises(RuntimeError, match=str(context_path)):
        load_context_file(str(context_path))


def test_the_run_knows_its_issue_so_the_pull_request_can_close_it():
    claimed = LoopCycleInput(RunId="r", PinId="p", ContentHash="h", CycleNumber=1, Closure={},
                             TaskId="t-1", Repo="o/r", Description="Store tasks", GithubIssueNumber=7)
    assert _build_state_from_input(claimed, {})["github_issue_number"] == 7
