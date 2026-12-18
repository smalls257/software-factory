"""Verify the local sandbox honors the partial-clone contract."""
import os
from unittest.mock import patch, MagicMock


def _capture_clone_argv(env_clone_filter=None, env_vars=None):
    from factory.agent_workspace import local as sandbox_local

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        result = MagicMock()
        result.returncode = 0
        result.stdout = ""
        result.stderr = ""
        return result

    env = dict(os.environ)
    env.pop("FACTORY_CLONE_FILTER", None)
    if env_clone_filter is not None:
        env["FACTORY_CLONE_FILTER"] = env_clone_filter

    with patch.dict(os.environ, env, clear=True), \
         patch("subprocess.run", side_effect=fake_run), \
         patch("factory.isolation.get_isolation") as mock_iso:
        mock_iso.return_value.wrap_command.side_effect = lambda argv: argv
        sandbox_local._clone_repo(
            repo_url="https://example.com/repo.git",
            repo_dir="/tmp/fake-repo",
            env_vars=env_vars or {},
            on_output=None,
        )
    return captured["cmd"]


def test_local_clone_uses_partial_clone_by_default():
    cmd = _capture_clone_argv()
    assert "--filter=blob:none" in cmd
    assert "--depth=1" not in cmd


def test_local_clone_honors_empty_env_override():
    cmd = _capture_clone_argv(env_clone_filter="")
    # Empty override = full clone: neither flag present.
    assert "--filter=blob:none" not in cmd
    assert "--depth=1" not in cmd


def test_local_clone_sends_the_token_as_a_password_not_a_username():
    """`https://TOKEN@github.com` makes git treat the token as a username and prompt
    for a password, which fails with no terminal; every local run failed to clone."""
    cmd = _capture_clone_argv(env_vars={"GITHUB_TOKEN": "tok123"})
    assert "https://x-access-token:tok123@example.com/repo.git" in cmd
