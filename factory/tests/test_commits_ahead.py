"""The branch-versus-base question is answered from history, whatever the working tree holds."""

from __future__ import annotations

from factory.commits_ahead import count_commits_ahead
from factory.result import Err, Ok
from factory.tests.git_fixtures import clone_with_main, commit_file, git


def _git_in(clone):
    return lambda *args: git(clone, *args)


def test_counts_each_commit_beyond_main(tmp_path) -> None:
    clone = clone_with_main(tmp_path)
    commit_file(clone, "a.ts")
    commit_file(clone, "b.ts")
    assert count_commits_ahead(_git_in(clone)) == Ok(2)


def test_a_fresh_branch_is_zero_ahead_even_with_a_dirty_tree(tmp_path) -> None:
    clone = clone_with_main(tmp_path)
    (clone / "dirty.ts").write_text("x\n")
    assert count_commits_ahead(_git_in(clone)) == Ok(0)


def test_an_unknown_base_is_an_error_not_a_zero(tmp_path) -> None:
    import subprocess
    clone = clone_with_main(tmp_path)
    git_quiet = lambda *args: subprocess.run(["git", *args], cwd=clone, capture_output=True, text=True)
    assert isinstance(count_commits_ahead(git_quiet, "origin/nope"), Err)
