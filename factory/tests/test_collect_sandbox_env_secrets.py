"""The worker's own vendor API key is not sandbox config and must not be copied in."""
import pytest

from factory.cycle_provider_env import NonRetryableCycleError
from factory import workspace_prep


def test_collect_sandbox_env_omits_the_worker_vendor_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-worker-ambient-key")
    monkeypatch.setenv("LANGFUSE_HOST", "http://langfuse.invalid")
    monkeypatch.setattr(workspace_prep, "get_installation_token", lambda **_kw: "gh-token")

    env = workspace_prep.collect_sandbox_env("octo/todo-app")

    assert "ANTHROPIC_API_KEY" not in env
    assert "sk-ant-worker-ambient-key" not in env.values()
    assert env["LANGFUSE_HOST"] == "http://langfuse.invalid"


def test_sandbox_token_is_scoped_to_the_run_repo(monkeypatch):
    """The agent can read this token, so it must reach only the run's repository."""
    seen: dict = {}

    def fake_token(identity="primary", repositories=None, permissions=None):
        seen.update(repositories=repositories, permissions=permissions)
        return "gh-token"

    monkeypatch.setattr(workspace_prep, "get_installation_token", fake_token)

    env = workspace_prep.collect_sandbox_env("octo/todo-app")

    assert env["GITHUB_TOKEN"] == "gh-token"
    assert seen == {"repositories": ["todo-app"], "permissions": {"contents": "write", "metadata": "read", "pull_requests": "write"}}


def test_a_run_without_a_repo_gets_no_github_token_at_all(monkeypatch):
    """With no repository to narrow to, minting any token would hand the sandbox the whole installation."""
    minted: list = []
    monkeypatch.setattr(workspace_prep, "get_installation_token", lambda **kw: minted.append(kw) or "t")

    for repo in (None, ""):
        env = workspace_prep.collect_sandbox_env(repo)
        assert "GITHUB_TOKEN" not in env

    assert minted == []


def test_the_langfuse_secret_key_is_not_copied_into_the_sandbox(monkeypatch):
    """Every agent of the run reads the container env; tracing keeps its keys on the worker side."""
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-ambient-secret")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-public")
    monkeypatch.setattr(workspace_prep, "get_installation_token", lambda **_kw: "gh-token")

    env = workspace_prep.collect_sandbox_env("octo/todo-app")

    assert "LANGFUSE_SECRET_KEY" not in env
    assert "sk-lf-ambient-secret" not in env.values()


def test_a_classic_pat_is_refused_for_the_sandbox(monkeypatch):
    """A classic ghp_ token reaches every repo its owner can; the agent can read it, so the run stops."""
    monkeypatch.delenv("FACTORY_ALLOW_CLASSIC_PAT_IN_SANDBOX", raising=False)
    monkeypatch.setattr(workspace_prep, "get_installation_token", lambda **_kw: "ghp_" + "a" * 36)

    with pytest.raises(NonRetryableCycleError, match="classic"):
        workspace_prep.collect_sandbox_env("octo/todo-app")


def test_a_fine_grained_token_is_accepted(monkeypatch):
    monkeypatch.setattr(workspace_prep, "get_installation_token", lambda **_kw: "github_pat_" + "a" * 40)

    assert workspace_prep.collect_sandbox_env("octo/todo-app")["GITHUB_TOKEN"].startswith("github_pat_")


def test_the_classic_pat_refusal_can_be_overridden_loudly(monkeypatch, caplog):
    monkeypatch.setenv("FACTORY_ALLOW_CLASSIC_PAT_IN_SANDBOX", "1")
    monkeypatch.setattr(workspace_prep, "get_installation_token", lambda **_kw: "ghp_" + "a" * 36)

    env = workspace_prep.collect_sandbox_env("octo/todo-app")

    assert env["GITHUB_TOKEN"].startswith("ghp_")
    assert "FACTORY_ALLOW_CLASSIC_PAT_IN_SANDBOX" in caplog.text
