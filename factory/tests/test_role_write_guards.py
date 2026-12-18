"""A role's folder locks must not outlive the role."""
import subprocess

import pytest

from factory import role_runner, role_workspace_locks
from factory.agent_workspace import CONTAINER_WORKSPACE


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "todos.ts").write_text("")
    (tmp_path / "src" / "todos.test.ts").write_text("")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)

    def run_here(container_id, cmd, cwd=None, timeout=None):
        assert cwd == CONTAINER_WORKSPACE  # a host path does not exist in the sandbox
        return subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True)

    monkeypatch.setattr(role_workspace_locks, "exec_in_sandbox", run_here)
    return tmp_path


def _owner_can_write(path) -> bool:
    return bool(path.stat().st_mode & 0o200)


def test_listed_folder_is_locked(workspace):
    role_runner._enforce_readonly({"readonly": ["tests/"]}, "c1", "coder")
    assert not _owner_can_write(workspace / "tests" / "test_a.py")


def test_role_without_guards_does_not_inherit_the_previous_lock(workspace):
    role_runner._enforce_readonly({"readonly": ["tests/"]}, "c1", "coder")
    role_runner._enforce_readonly({"readonly": []}, "c1", "coder")
    assert _owner_can_write(workspace / "tests" / "test_a.py")


def test_the_test_files_token_locks_colocated_tests_only(workspace):
    role_runner._enforce_readonly({"readonly": ["@test-files"]}, "c1", "coder")
    assert not _owner_can_write(workspace / "src" / "todos.test.ts")
    assert not _owner_can_write(workspace / "tests" / "test_a.py")
    assert _owner_can_write(workspace / "src" / "todos.ts")


def test_the_all_but_test_files_token_locks_everything_else(workspace):
    role_runner._enforce_readonly({"readonly": ["@all-but-test-files"]}, "c1", "coder")
    assert not _owner_can_write(workspace / "src" / "todos.ts")
    assert _owner_can_write(workspace / "src" / "todos.test.ts")


def test_a_folder_the_repository_does_not_have_is_not_a_warning(workspace, caplog):
    role_runner._enforce_readonly({"readonly": ["no-such-folder/"]}, "c1", "coder")
    assert not [record for record in caplog.records if record.levelname == "WARNING"]


def test_the_lock_log_names_the_role_it_locked_for(workspace, caplog):
    caplog.set_level("INFO")
    role_runner._enforce_readonly({"readonly": ["@test-files"]}, "c1", "coder_hosted")
    messages = [record.getMessage() for record in caplog.records]
    assert "Locked 2 files read-only for role coder_hosted" in messages
    assert not [record for record in caplog.records if record.levelname == "WARNING"]


def test_a_symlink_in_the_lock_set_does_not_lock_what_it_points_at(workspace):
    (workspace / "tests" / "link.ts").symlink_to(workspace / "src" / "todos.ts")
    (workspace / "tests" / "dangling.ts").symlink_to(workspace / "nowhere")

    role_runner._enforce_readonly({"readonly": ["tests/"]}, "c1", "test_writer")

    assert _owner_can_write(workspace / "src" / "todos.ts")
    assert not _owner_can_write(workspace / "tests" / "test_a.py")
