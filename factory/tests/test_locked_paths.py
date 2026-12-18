"""An agent's changes to folders it may only read do not survive its turn."""

from __future__ import annotations

from factory.result import Ok
from factory.tests._engine_toolchains import RUN_TOOLCHAINS
import subprocess

import pytest
from factory.tests._pinned_provider_stubs import LOCAL_PROVIDER, stamp_of

from factory import locked_paths
from factory.agent_workspace import CONTAINER_WORKSPACE
from factory.agents.backends.pi import PIResult
from factory.generic_agent_runner import run_generic_agent
from factory.locked_paths import (
    LockedPathsError, ReadonlyConfigError, locked_paths_kept, remember_locked_paths, readonly_paths, readonly_pathspecs,
    undo_locked_changes, with_undo_note,
)

_LOCKS_TESTS = {"readonly": ["tests/"]}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def run_here(_container_id, cmd, cwd=None, timeout=None):
        assert cwd == CONTAINER_WORKSPACE  # a host path does not exist in the sandbox
        return subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True)

    monkeypatch.setattr(locked_paths, "exec_in_sandbox", run_here)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "a b.py").write_text("committed")
    (tmp_path / "main.py").write_text("old")
    for cmd in (["init", "-q"], ["add", "-A"],
                ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
        subprocess.run(["git", *cmd], cwd=tmp_path, check=True)
    return tmp_path


def test_edits_additions_and_deletions_are_undone_and_other_work_is_kept(repo):
    (repo / "tests" / "gone.py").write_text("uncommitted work of the previous agent")
    locked = remember_locked_paths(_LOCKS_TESTS, "c1")
    (repo / "tests" / "a b.py").write_text("tampered")
    (repo / "tests" / "new.py").write_text("extra")
    (repo / "tests" / "gone.py").unlink()
    (repo / "main.py").write_text("new")

    undone = undo_locked_changes(locked)

    assert sorted(undone) == ["tests/a b.py", "tests/gone.py", "tests/new.py"]
    assert (repo / "tests" / "a b.py").read_text() == "committed"
    assert (repo / "tests" / "gone.py").read_text() == "uncommitted work of the previous agent"
    assert not (repo / "tests" / "new.py").exists()
    assert (repo / "main.py").read_text() == "new"


def test_changes_the_agent_committed_are_undone_too(repo):
    locked = remember_locked_paths(_LOCKS_TESTS, "c1")
    (repo / "tests" / "a b.py").write_text("tampered")
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "y"], cwd=repo, check=True)
    assert undo_locked_changes(locked) == ["tests/a b.py"]
    assert (repo / "tests" / "a b.py").read_text() == "committed"


def test_a_fully_read_only_agent_may_still_write_its_report(repo):
    locked = remember_locked_paths({"readonly": ["."]}, "c1")
    (repo / ".pi-output").mkdir()
    (repo / ".pi-output" / "reviewer.json").write_text("{}")
    assert undo_locked_changes(locked) == []
    assert (repo / ".pi-output" / "reviewer.json").exists()


def test_nothing_looks_staged_and_a_missing_folder_is_fine(repo):
    locked = remember_locked_paths({"readonly": ["no-such-folder/"]}, "c1")
    (repo / "main.py").write_text("new")
    assert undo_locked_changes(locked) == []
    staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=repo, capture_output=True, text=True)
    assert staged.stdout == ""


def test_a_failed_check_is_an_error(repo):
    locked = remember_locked_paths(_LOCKS_TESTS, "c1")
    (repo / ".git" / "HEAD").unlink()
    with pytest.raises(LockedPathsError):
        undo_locked_changes(locked)


def test_the_report_says_what_was_undone():
    result = with_undo_note({"agent_report": {"summary": "Done."}}, ["tests/a.py"])
    assert result["agent_report"]["summary"].startswith("Done.")
    assert "tests/a.py" in result["agent_report"]["summary"]


def test_changes_are_undone_when_the_agent_fails(repo):
    with pytest.raises(RuntimeError, match="agent died"):
        with locked_paths_kept(_LOCKS_TESTS, "c1") as undone:
            (repo / "tests" / "a b.py").write_text("tampered")
            raise RuntimeError("agent died")
    assert undone == ["tests/a b.py"]
    assert (repo / "tests" / "a b.py").read_text() == "committed"


@pytest.mark.asyncio
async def test_an_agent_run_undoes_locked_changes_and_says_so(repo, monkeypatch):
    def tampering_agent(**_kwargs):
        (repo / "tests" / "a b.py").chmod(0o644)  # the agent owns its files, so it can unlock them
        (repo / "tests" / "a b.py").write_text("tampered")
        (repo / "main.py").write_text("new")
        return PIResult(text='{"summary": "Fixed it."}', tokens=1, status="completed", returncode=0, raw_stderr="")

    def run_here(_container_id, cmd, cwd=None, timeout=None):
        assert cwd == CONTAINER_WORKSPACE  # a host path does not exist in the sandbox
        return subprocess.run(cmd, cwd=repo, capture_output=True, text=True)

    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))
    monkeypatch.setattr("factory.role_workspace_locks.exec_in_sandbox", run_here)
    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", tampering_agent)
    config = {"node_name": "coder", "task_prompt_template": "t", "model": "m", "provider_id": "p",
              "resolved_provider": LOCAL_PROVIDER, "resolved_engine": stamp_of(LOCAL_PROVIDER),
              "execution_environment": {"readonly": ["tests/"]}}

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(repo), "container_id": "c1"}, config, run_id="r1")

    assert "error" not in result
    assert (repo / "tests" / "a b.py").read_text() == "committed"
    assert (repo / "main.py").read_text() == "new"
    assert "tests/a b.py" in result["agent_report"]["summary"]


def test_the_error_says_why_docker_could_not_start_the_command(monkeypatch):
    refused = subprocess.CompletedProcess([], 127, stdout="OCI runtime exec failed: no such directory", stderr="")
    monkeypatch.setattr(locked_paths, "exec_in_sandbox", lambda *_args, **_kwargs: refused)
    with pytest.raises(LockedPathsError, match="no such directory"):
        remember_locked_paths(_LOCKS_TESTS, "c1")


def test_readonly_paths_normalizes_every_accepted_shape():
    assert readonly_paths(None) == [] and readonly_paths(False) == []
    assert readonly_paths(True) == ["."]
    assert readonly_paths(["tests/", "docs"]) == ["tests/", "docs"]


@pytest.mark.parametrize("bad", ["x", 3, ["a", 1], {"a": 1}])
def test_readonly_paths_refuses_anything_else(bad):
    with pytest.raises(ReadonlyConfigError):
        readonly_paths(bad)


def test_local_mode_undoes_changes_in_the_workspace(repo, monkeypatch):
    monkeypatch.undo()  # no sandbox: the workspace is a plain folder on this machine
    monkeypatch.setattr("factory.isolation._MODE", "none")  # captured at import, so the env var is too late
    with locked_paths_kept(_LOCKS_TESTS, None, workspace=str(repo)) as undone:
        (repo / "tests" / "a b.py").write_text("tampered")
        (repo / "main.py").write_text("new")
    assert undone == ["tests/a b.py"]
    assert (repo / "tests" / "a b.py").read_text() == "committed"
    assert (repo / "main.py").read_text() == "new"


def test_readonly_folders_without_container_or_workspace_raise():
    with pytest.raises(LockedPathsError):
        with locked_paths_kept(_LOCKS_TESTS, None):
            pass


def test_no_readonly_folders_needs_no_container_or_workspace():
    with locked_paths_kept({}, None) as undone:
        pass
    assert undone == []


@pytest.fixture
def colocated(repo):
    (repo / "src").mkdir()
    (repo / "src" / "todos.ts").write_text("code")
    (repo / "src" / "todos.test.ts").write_text("test")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "z"], cwd=repo, check=True)
    return repo


def _tamper_with_both(repo):
    (repo / "src" / "todos.ts").write_text("new code")
    (repo / "src" / "todos.test.ts").write_text("new test")


def test_the_test_files_token_locks_a_colocated_test_and_leaves_the_code_editable(colocated):
    locked = remember_locked_paths({"readonly": ["@test-files"]}, "c1")
    _tamper_with_both(colocated)
    assert undo_locked_changes(locked) == ["src/todos.test.ts"]
    assert (colocated / "src" / "todos.ts").read_text() == "new code"


def test_the_all_but_test_files_token_locks_the_code_and_leaves_a_colocated_test_editable(colocated):
    locked = remember_locked_paths({"readonly": ["@all-but-test-files"]}, "c1")
    _tamper_with_both(colocated)
    (colocated / "tests" / "a b.py").write_text("test folder edit")
    assert undo_locked_changes(locked) == ["src/todos.ts"]
    assert (colocated / "src" / "todos.test.ts").read_text() == "new test"
    assert (colocated / "tests" / "a b.py").read_text() == "test folder edit"


def test_the_all_but_test_files_token_still_lets_the_agent_write_its_report(colocated):
    locked = remember_locked_paths({"readonly": ["@all-but-test-files"]}, "c1")
    (colocated / ".pi-output").mkdir()
    (colocated / ".pi-output" / "test_writer.json").write_text("{}")
    assert undo_locked_changes(locked) == []


def test_a_token_mixes_with_plain_folders(colocated):
    assert readonly_pathspecs(readonly_paths(["docs/", "@test-files"]))[0] == "docs/"


def test_an_unknown_token_raises_instead_of_locking_nothing():
    with pytest.raises(ReadonlyConfigError, match="@tests-files"):
        readonly_paths(["@tests-files"])


def test_all_but_test_files_cannot_hide_a_folder_beside_it():
    with pytest.raises(ReadonlyConfigError):
        readonly_pathspecs(["@all-but-test-files", "docs/"])


def test_plain_folders_keep_their_meaning():
    assert readonly_pathspecs(readonly_paths(["tests/", "src/"])) == ["tests/", "src/"]
    assert readonly_pathspecs(readonly_paths(True)) == ["."]


def test_a_whole_workspace_lock_swallows_the_all_but_test_files_exclusions():
    assert readonly_pathspecs(["@all-but-test-files", "."]) == ["."]


def test_restoring_a_code_file_named_like_a_glob_does_not_revert_the_test_writers_edits(colocated):
    # "src/*.ts" read as a pattern also matches src/todos.test.ts, which the test writer may edit.
    (colocated / "src" / "*.ts").write_text("committed")
    subprocess.run(["git", "add", "-A"], cwd=colocated, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "g"], cwd=colocated, check=True)
    locked = remember_locked_paths({"readonly": ["@all-but-test-files"]}, "c1")
    (colocated / "src" / "*.ts").write_text("tampered")
    (colocated / "src" / "todos.test.ts").write_text("the test writer's own work")

    assert undo_locked_changes(locked) == ["src/*.ts"]
    assert (colocated / "src" / "*.ts").read_text() == "committed"
    assert (colocated / "src" / "todos.test.ts").read_text() == "the test writer's own work"
