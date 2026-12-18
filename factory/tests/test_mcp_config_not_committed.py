"""Runtime plumbing (.pi/mcp.json holds MCP tokens) must never reach a customer PR.

Cleanup can fail or be skipped (crash, kill), so the guarantee is an ignore rule
in the clone itself, not only a delete after the run.
"""
import subprocess
from unittest.mock import patch

from factory.agents.backends import _pi_workspace, pi
from factory.tests._engine_toolchains import PI_TOOLCHAIN

MCP_ENV = {
    "OPENAI_API_KEY": "k",
    "FACTORY_MCP_SERVERS": '{"ctx": {"url": "http://mcp.invalid", "headers": {"Authorization": "Bearer secret"}}}',
}


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def _init_repo(path):
    _git(path, "init", "-q")
    (path / "README.md").write_text("x\n")
    _git(path, "add", "."), _git(path, "-c", "user.email=a@b", "-c", "user.name=n", "commit", "-qm", "i")


def test_local_mcp_config_is_not_staged_by_git_add_all(tmp_path, monkeypatch):
    monkeypatch.setattr("factory.isolation._MODE", "none")
    _init_repo(tmp_path)
    pi._write_pi_config(None, str(tmp_path), MCP_ENV)
    assert (tmp_path / ".pi" / "mcp.json").exists()

    _git(tmp_path, "add", "-A")
    assert ".pi/" not in _git(tmp_path, "status", "--porcelain")


def test_excluding_twice_does_not_duplicate_the_ignore_rule(tmp_path, monkeypatch):
    monkeypatch.setattr("factory.isolation._MODE", "none")
    _init_repo(tmp_path)
    pi._exclude_pi_dir_from_git(None, str(tmp_path))
    pi._exclude_pi_dir_from_git(None, str(tmp_path))
    lines = (tmp_path / ".git" / "info" / "exclude").read_text().splitlines()
    assert lines.count(".pi/") == 1


def test_container_branch_excludes_pi_dir_before_writing_mcp_config():
    calls: list[str] = []

    def fake_exec(container_id, cmd, cwd=None, timeout=None):
        calls.append("exec")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    with patch.object(_pi_workspace.agent_workspace, "exec_in_sandbox", side_effect=fake_exec), \
         patch.object(_pi_workspace.agent_workspace, "write_sandbox_file",
                      side_effect=lambda *a, **k: calls.append("write")):
        pi._write_pi_config("cid", "/workspace/repo", MCP_ENV, PI_TOOLCHAIN)

    assert calls.index("exec") < calls.index("write")


def test_failed_exclusion_aborts_rather_than_writing_tokens_unignored():
    failure = subprocess.CompletedProcess([], 1, "", "read-only fs")
    with patch.object(_pi_workspace.agent_workspace, "exec_in_sandbox", return_value=failure), \
         patch.object(_pi_workspace.agent_workspace, "write_sandbox_file") as write:
        try:
            pi._write_pi_config("cid", "/workspace/repo", MCP_ENV, PI_TOOLCHAIN)
        except RuntimeError as exc:
            assert "read-only fs" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")
    write.assert_not_called()


def test_container_mcp_config_is_removed_when_the_agent_exits():
    with patch.object(_pi_workspace.agent_workspace, "exec_in_sandbox",
                      return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
        pi._remove_sandbox_files("cid", ["/workspace/repo/.pi/mcp.json"])

    assert run.call_args.args[1] == ["rm", "-f", "/workspace/repo/.pi/mcp.json"]
