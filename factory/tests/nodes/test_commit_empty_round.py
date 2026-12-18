"""An empty revision round must not fail a run whose branch already carries real work."""

from __future__ import annotations

from unittest.mock import patch

from factory.nodes.commit_and_push import commit_and_push_node
from factory.tests.git_fixtures import clone_with_main, commit_file, local_git_runner

_MODULE = "factory.nodes.commit_and_push"


def _run_node_with_clean_tree(base_state, clone):
    state = base_state.model_copy(update={"workspace": str(clone)})
    with patch(f"{_MODULE}.get_installation_token", return_value="tok"), \
         patch(f"{_MODULE}.commit_and_push", return_value=None), \
         patch(f"{_MODULE}.run_in_sandbox", side_effect=local_git_runner(clone), create=True):
        return commit_and_push_node(state)


def test_an_empty_round_continues_when_earlier_rounds_committed_work(base_state, tmp_path, caplog) -> None:
    clone = clone_with_main(tmp_path)
    commit_file(clone)
    with caplog.at_level("INFO"):
        result = _run_node_with_clean_tree(base_state, clone)
    assert result["error"] is None
    assert "already has 1 commit(s) ahead of base" in caplog.text


def test_an_empty_round_still_fails_loudly_when_the_branch_has_no_work(base_state, tmp_path) -> None:
    clone = clone_with_main(tmp_path)
    result = _run_node_with_clean_tree(base_state, clone)
    assert result["error"].startswith("Nothing to commit")


def test_an_unanswerable_history_question_fails_loudly_with_the_reason(base_state, tmp_path) -> None:
    clone = tmp_path / "not-a-repo"
    clone.mkdir()
    result = _run_node_with_clean_tree(base_state, clone)
    assert result["error"].startswith("Nothing to commit")
    assert "cannot count commits ahead of origin/main" in result["error"]
