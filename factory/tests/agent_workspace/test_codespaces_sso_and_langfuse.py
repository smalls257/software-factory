"""Codespaces Enterprise SSO login-shell, pre-flight `gh` auth, and Langfuse `-R` tunnel tests.

HARD $0.00 GITHUB BILLING GUARDRAIL:
Every test uses a local fake `gh` executable or monkeypatched `_gh` shim backed
by `tmp_path` — zero real GitHub Codespaces are ever created.
"""

from __future__ import annotations

import os
import shlex
import stat
import subprocess
from pathlib import Path

import pytest

from factory.agent_workspace import _codespaces_ssh, codespaces, dispatcher
from factory.cycle_input import LoopCycleInput
from factory.observability import agent_trace_env
from factory.pipeline_setup import _resolve_sandbox_mode

RUN_ID = "11111111-2222-4333-8444-555555555555"
REPO_URL = "https://github.com/acme/target-repo.git"
CODESPACE = "acme-target-cs-local"

_FAKE_GH_SCRIPT = """#!/usr/bin/env python3
import json, os, subprocess, sys

root = os.environ["FAKE_CODESPACE_ROOT"]
log_file = os.environ["FAKE_GH_LOG"]
argv = sys.argv[1:]

with open(log_file, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(argv) + "\\n")

if argv[:2] == ["auth", "status"]:
    if os.environ.get("FAKE_GH_UNAUTHENTICATED") == "1":
        sys.stderr.write("You are not logged into any GitHub hosts. Run gh auth login to authenticate.\\n")
        sys.exit(1)
    sys.stdout.write("Logged in to github.com\\n")
    sys.exit(0)

if argv[:2] == ["codespace", "create"]:
    sys.stdout.write(os.environ.get("FAKE_CODESPACE_NAME", "acme-target-cs-local") + "\\n")
    sys.exit(0)

if argv[:2] == ["codespace", "delete"]:
    sys.exit(0)

if argv[:2] == ["codespace", "ssh"]:
    sep = argv.index("--")
    after = argv[sep + 1:]
    remote_cmd = after[-1]
    remote_home = os.path.join(root, "home")
    clean_env = {
        "HOME": remote_home,
        "USER": "codespace",
        "PATH": "/usr/bin:/bin",
    }
    proc = subprocess.run(
        ["/bin/sh", "-c", remote_cmd],
        input=sys.stdin.read() if not sys.stdin.isatty() else None,
        text=True,
        capture_output=True,
        env=clean_env,
    )
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    sys.exit(proc.returncode)

sys.stderr.write(f"unexpected fake gh args: {argv}\\n")
sys.exit(2)
"""


@pytest.fixture
def fake_codespace_env(tmp_path: Path, monkeypatch):
    cs_root = tmp_path / "codespace_fs"
    remote_home = cs_root / "home"
    local_bin = remote_home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    shared_dir = cs_root / "shared"
    shared_dir.mkdir(parents=True)
    remote_ws = cs_root / "workspace" / "repo"
    remote_ws.mkdir(parents=True)
    remote_env_file = cs_root / "tmp_factory_env"
    gh_log = tmp_path / "gh_calls.jsonl"

    # Simulated Codespace user ~/.profile with Enterprise SSO session.
    (remote_home / ".profile").write_text(
        'export CLAUDE_ENTERPRISE_SSO_TOKEN="sso-codespace-ambient-session"\n',
        encoding="utf-8",
    )
    # Simulated target-repo GitHub Codespaces Secret in shared/.env.
    shared_env_file = shared_dir / ".env"
    shared_env_file.write_text("TARGET_REPO_SECRET=from-codespace-secrets\n", encoding="utf-8")

    # Simulated CLI-engine binary installed inside the Codespace user's ~/.local/bin.
    fake_cli = local_bin / "cli-stub"
    fake_cli.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os\n"
        "print(json.dumps({\n"
        '  "sso": os.environ.get("CLAUDE_ENTERPRISE_SSO_TOKEN"),\n'
        '  "repo_secret": os.environ.get("TARGET_REPO_SECRET"),\n'
        '  "has_ambient_key": "ANTHROPIC_API_KEY" in os.environ,\n'
        '  "langfuse_host": os.environ.get("LANGFUSE_HOST"),\n'
        "}))\n",
        encoding="utf-8",
    )
    fake_cli.chmod(0o755)

    fake_gh = tmp_path / "gh"
    fake_gh.write_text(_FAKE_GH_SCRIPT, encoding="utf-8")
    fake_gh.chmod(fake_gh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    monkeypatch.setattr(_codespaces_ssh, "GH", str(fake_gh))
    monkeypatch.setattr(_codespaces_ssh, "REMOTE_ENV_FILE", str(remote_env_file))
    monkeypatch.setattr(codespaces, "REMOTE_ENV_FILE", str(remote_env_file))
    monkeypatch.setattr(_codespaces_ssh, "CODESPACES_SHARED_ENV", str(shared_env_file))
    monkeypatch.setattr(_codespaces_ssh, "CONTAINER_WORKSPACE", str(remote_ws))
    monkeypatch.setattr(codespaces, "CONTAINER_WORKSPACE", str(remote_ws))
    monkeypatch.setattr(codespaces, "_link_workspace", lambda _name, _slug: None)
    monkeypatch.setenv("FAKE_CODESPACE_ROOT", str(cs_root))
    monkeypatch.setenv("FAKE_GH_LOG", str(gh_log))
    monkeypatch.setenv("FAKE_CODESPACE_NAME", CODESPACE)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("FAKE_GH_UNAUTHENTICATED", raising=False)

    return {
        "remote_env_file": remote_env_file,
        "remote_ws": remote_ws,
        "gh_log": gh_log,
    }


def test_login_shell_preserves_codespace_sso_and_never_writes_the_ambient_key_to_factory_env(
    fake_codespace_env,
):
    name, ws = codespaces.create_sandbox(
        repo_url=REPO_URL,
        branch="feat/sso",
        env_vars={
            "GITHUB_TOKEN": "ghs_install_tok",
            "FACTORY_AUTH_MODE": "ambient_sso",
            "PI_PROVIDER": "cli_family",
            "ANTHROPIC_API_KEY": "sk-ant-stale-worker-key",
        },
        run_id=RUN_ID,
    )
    assert name == CODESPACE

    written_env = fake_codespace_env["remote_env_file"].read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY" not in written_env
    assert "GITHUB_TOKEN" in written_env

    proc = codespaces.open_interactive_process(
        CODESPACE,
        ["cli-stub"],
        {
            "FACTORY_AUTH_MODE": "ambient_sso",
            "PI_PROVIDER": "cli_family",
            "ANTHROPIC_API_KEY": "sk-ant-stale-worker-key",
            "LANGFUSE_HOST": "http://langfuse:3000",
        },
        cwd=ws,
    )
    stdout, stderr = proc.communicate(timeout=10)
    assert proc.returncode == 0, stderr

    observed = __import__("json").loads(stdout.strip())
    assert observed["sso"] == "sso-codespace-ambient-session"
    assert observed["repo_secret"] == "from-codespace-secrets"
    assert observed["has_ambient_key"] is False
    assert observed["langfuse_host"] == "http://localhost:3000"


def test_langfuse_gets_no_reverse_tunnel_but_its_url_is_still_rewritten_to_localhost():
    env = {"PI_PROVIDER": "cli_family", "LANGFUSE_HOST": "http://langfuse:3000", "LANGFUSE_BASE_URL": "http://langfuse:3000"}
    argv = codespaces.interactive_argv(CODESPACE, ["cli-stub", "-p", "hi"], env, "/workspace/repo")
    # F-21: only the model endpoint is tunneled; Langfuse would expose every prompt and completion.
    assert "-R" not in argv

    remote_words = shlex.split(argv[-1])
    assert remote_words[:2] == ["bash", "-lc"]
    assert "LANGFUSE_HOST=http://localhost:3000" in remote_words[2]
    assert "LANGFUSE_BASE_URL=http://localhost:3000" in remote_words[2]
    assert "langfuse:3000" not in remote_words[2]


def test_langfuse_off_adds_zero_reverse_tunnel_flags(monkeypatch):
    monkeypatch.setenv("LANGFUSE_ENABLED", "false")
    monkeypatch.setenv("LANGFUSE_HOST", "http://langfuse:3000")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf")

    trace_env = agent_trace_env(session_id="sess-1")
    assert trace_env == {}

    argv = codespaces.interactive_argv(
        CODESPACE, ["cli-stub", "-p", "hi"], {"PI_PROVIDER": "cli_family", **trace_env}, "/workspace/repo",
    )
    assert "-R" not in argv
    assert "3000" not in " ".join(argv)


def test_preflight_gh_auth_fails_fast_with_actionable_message(fake_codespace_env, monkeypatch):
    monkeypatch.setenv("FAKE_GH_UNAUTHENTICATED", "1")
    with pytest.raises(RuntimeError, match="gh auth login"):
        codespaces.create_sandbox(
            repo_url=REPO_URL, branch="feat/sso", env_vars={}, run_id=RUN_ID,
        )


def test_resolve_sandbox_mode_and_dispatcher_normalize_case(monkeypatch):
    inp = LoopCycleInput(
        TaskId="t1", RunId=RUN_ID, PinId="p1", ContentHash="h1", CycleNumber=0,
        Closure={"entry_node": "coder", "sandbox_mode": "  Codespaces ", "nodes": [], "edges": []},
    )
    assert _resolve_sandbox_mode(inp) == "codespaces"

    inp_docker = LoopCycleInput(
        TaskId="t2", RunId=RUN_ID, PinId="p1", ContentHash="h1", CycleNumber=0,
        Closure={"entry_node": "coder", "nodes": [], "edges": []},
        SandboxMode="Docker",
    )
    assert _resolve_sandbox_mode(inp_docker) == "docker"

    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "Codespaces")
    assert dispatcher._sandbox_mode() == "codespaces"
