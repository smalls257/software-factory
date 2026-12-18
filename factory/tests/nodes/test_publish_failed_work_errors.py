"""publish_failed_work must report a draft PR it could not open, and must not hide programmer errors."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, patch

import httpx
import pytest

from factory.nodes.publish_failed_work import _push_branch, publish_failed_work_node
from factory.tests.git_fixtures import clone_with_main, commit_file

_MODULE = "factory.nodes.publish_failed_work"


def _stubs(post):
    return (
        patch(f"{_MODULE}.get_installation_token", return_value="tok"),
        patch(f"{_MODULE}._has_no_work_to_publish", return_value=False, create=True),
        patch(f"{_MODULE}._push_branch", return_value=None),
        patch(f"{_MODULE}.httpx.post", side_effect=post),
    )


def _publish(state, post):
    token, has_work, pushed, http = _stubs(post)
    with token, has_work, pushed, http:
        return publish_failed_work_node(state)


def _refuse_to_open_pull_request(*_args, **_kwargs):
    raise httpx.ConnectError("github unreachable")


def test_unopened_pull_request_is_reported_in_error(base_state):
    state = base_state.model_copy(update={"error": "tests failed"})
    result = _publish(state, _refuse_to_open_pull_request)
    assert result.status.value == "failed"
    assert result.error.startswith("tests failed")
    assert "publish_failed_work could not publish" in result.error
    assert "github unreachable" in result.error


def test_unopened_pull_request_is_reported_without_original_error(base_state):
    result = _publish(base_state, _refuse_to_open_pull_request)
    assert result.error.startswith("publish_failed_work could not publish")


def test_programmer_error_propagates(base_state):
    response = MagicMock(status_code=201)
    response.json.return_value = {"html_url": "https://example.test/pull/2"}  # no "number"
    with pytest.raises(KeyError):
        _publish(base_state, lambda *a, **k: response)


def test_published_pull_request_leaves_error_untouched(base_state):
    response = MagicMock(status_code=201)
    response.json.return_value = {"number": 2}
    result = _publish(base_state, lambda *a, **k: response)
    assert result.status.value == "failed"
    assert result.error is None


def _git_where_push_fails(cmd, cwd, container_id=None):
    if "push" not in cmd:
        return subprocess.CompletedProcess(cmd, 0, "", "")
    stderr = "fatal: unable to access 'https://x-access-token:s3cret@github.com/o/r/': 403"
    return subprocess.CompletedProcess(cmd, 128, "", stderr)


def test_failed_push_is_reported_without_the_token_and_opens_no_pull_request(base_state, tmp_path):
    state = base_state.model_copy(update={"workspace": str(tmp_path)})
    opened = []
    with patch(f"{_MODULE}.get_installation_token", return_value="tok"), \
         patch(f"{_MODULE}._run", side_effect=_git_where_push_fails), \
         patch(f"{_MODULE}.httpx.post", side_effect=lambda *a, **k: opened.append(a)):
        result = publish_failed_work_node(state)
    assert "could not publish: push_branch" in result.error
    assert "s3cret" not in result.error
    assert opened == []


def test_missing_credentials_are_reported_not_raised(base_state):
    with patch(f"{_MODULE}.get_installation_token", side_effect=RuntimeError("identity not configured")):
        result = publish_failed_work_node(base_state)
    assert "could not publish: get_token" in result.error


def test_unfinished_work_is_pushed_with_a_fresh_token(base_state, tmp_path):
    """The clone's remote keeps the token from the start of the run, which GitHub later refuses."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "unfinished.py").write_text("x = 1\n")
    state = base_state.model_copy(update={"workspace": str(tmp_path)})
    pushed = []

    def git_without_network(cmd, cwd, container_id=None):
        if "push" in cmd:
            pushed.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)

    with patch(f"{_MODULE}._run", side_effect=git_without_network):
        assert _push_branch(state, "fresh") is None

    files = subprocess.run(["git", "show", "--name-only", "--format=", "HEAD"],
                           cwd=tmp_path, capture_output=True, text=True).stdout
    assert files.strip() == "unfinished.py"
    assert any(f"x-access-token:fresh@github.com/{state['repo']}.git" in part for part in pushed[0])


def test_the_title_is_one_line_however_long_the_ticket_is(base_state):
    titles = []
    response = MagicMock(status_code=201)
    response.json.return_value = {"number": 2}

    def post(*_args, json=None, **_kwargs):
        titles.append((json or {}).get("title"))
        return response

    _publish(base_state.model_copy(update={"task": "## Goal\n\nFix the list\n\n- [ ] many details"}), post)
    assert titles[0] == "[Agent - Failed] Fix the list"


def test_a_codespace_clone_is_committed_and_pushed_inside_the_sandbox(base_state):
    """A Codespace has no copy of the clone on the worker, so skipping the push would report unpushed work as published."""
    state = base_state.model_copy(update={"workspace": "/nonexistent/on/worker", "container_id": "cs-1"})
    in_sandbox = []

    def sandbox(cmd, cwd, container_id=None, timeout=None):
        in_sandbox.append((container_id, cmd))
        stdout = " M app.py\n" if "status" in cmd else ""
        return subprocess.CompletedProcess(cmd, 0, stdout, "")

    with patch(f"{_MODULE}.run_in_sandbox", side_effect=sandbox), \
         patch(f"{_MODULE}.subprocess.run", side_effect=AssertionError("git ran on the worker host")):
        assert _push_branch(state, "tok") is None
    commands = [" ".join(cmd) for _, cmd in in_sandbox]
    assert {cid for cid, _ in in_sandbox} == {"cs-1"}
    assert any(" commit " in c for c in commands) and any(" push " in c for c in commands)
    assert all("safe.directory=/workspace/repo" in c for c in commands)


def _no_http(*_args, **_kwargs):
    raise AssertionError("a branch with no commits must not reach GitHub")


def test_a_branch_with_no_commits_keeps_the_original_error_and_opens_no_pull_request(base_state, tmp_path, caplog) -> None:
    clone = clone_with_main(tmp_path)
    state = base_state.model_copy(update={"workspace": str(clone), "error": "There is no backend to add the endpoint to"})
    with patch(f"{_MODULE}.get_installation_token", return_value="tok"), \
         patch(f"{_MODULE}.httpx.post", side_effect=_no_http), patch(f"{_MODULE}.httpx.get", side_effect=_no_http), \
         caplog.at_level("INFO"):
        result = publish_failed_work_node(state)
    assert result.status.value == "failed"
    assert result.error == "There is no backend to add the endpoint to"
    assert "nothing to publish (no commits ahead of origin/main)" in caplog.text


def test_a_branch_with_commits_still_publishes_and_reports_a_rejected_push(base_state, tmp_path) -> None:
    clone = clone_with_main(tmp_path)
    commit_file(clone)
    state = base_state.model_copy(update={"workspace": str(clone), "error": "tests failed"})
    with patch(f"{_MODULE}.get_installation_token", return_value="tok"), \
         patch(f"{_MODULE}._push_branch", return_value="remote rejected"):
        result = publish_failed_work_node(state)
    assert result.error.startswith("tests failed")
    assert "could not publish: push_branch: remote rejected" in result.error


def test_unfinished_work_in_the_tree_counts_as_work_to_publish(base_state, tmp_path) -> None:
    clone = clone_with_main(tmp_path)
    (clone / "unfinished.py").write_text("x = 1\n")
    state = base_state.model_copy(update={"workspace": str(clone)})
    with patch(f"{_MODULE}.get_installation_token", return_value="tok"), \
         patch(f"{_MODULE}._push_branch", return_value=None), \
         patch(f"{_MODULE}.httpx.post", side_effect=_refuse_to_open_pull_request):
        result = publish_failed_work_node(state)
    assert "could not publish: open_draft_pr" in result.error
