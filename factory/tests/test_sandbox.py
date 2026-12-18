"""Tests for the sandbox dispatcher and local/docker backends."""

from __future__ import annotations

import os
import subprocess
import time
from unittest.mock import MagicMock, call, patch

import pytest


# ── Isolation strategies ───────────────────────────────────────────────────────

class TestNoIsolation:
    def test_wrap_command_is_passthrough(self):
        from factory.isolation.none import NoIsolation
        iso = NoIsolation()
        cmd = ["pi", "--mode", "rpc", "--recipe", "foo.yaml"]
        assert iso.wrap_command(cmd) == cmd

    def test_prepare_and_cleanup_are_noops(self, tmp_path):
        from factory.isolation.none import NoIsolation
        iso = NoIsolation()
        iso.prepare_workspace(str(tmp_path))
        iso.cleanup_workspace(str(tmp_path))
        # No exception = pass


class TestUnixUserIsolation:
    def test_wrap_command_prepends_sudo(self):
        from factory.isolation.unix_user import UnixUserIsolation, AGENT_USER
        iso = UnixUserIsolation()
        cmd = ["pi", "--mode", "rpc"]
        wrapped = iso.wrap_command(cmd)
        assert wrapped == ["sudo", "-E", "-u", AGENT_USER, "TMPDIR=/tmp", "--", "pi", "--mode", "rpc"]

    def test_prepare_workspace_creates_as_agent_user(self, tmp_path):
        from factory.isolation.unix_user import UnixUserIsolation, AGENT_USER
        iso = UnixUserIsolation()
        workspace = str(tmp_path / "repo")
        calls: list[tuple] = []
        def capture_run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")
        with patch("subprocess.run", side_effect=capture_run):
            iso.prepare_workspace(workspace)
        # Workspace is created under the agent user via sudo mkdir -p
        assert calls == [["sudo", "-u", AGENT_USER, "mkdir", "-p", workspace]]

    def test_cleanup_workspace_removes_as_agent_user(self, tmp_path):
        from factory.isolation.unix_user import UnixUserIsolation, AGENT_USER
        iso = UnixUserIsolation()
        calls: list[tuple] = []
        def capture_run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")
        with patch("subprocess.run", side_effect=capture_run):
            iso.cleanup_workspace(str(tmp_path))
        # Agent-owned workspace is removed via sudo rm -rf
        assert calls == [["sudo", "-u", AGENT_USER, "rm", "-rf", str(tmp_path)]]


class TestGetIsolation:
    def test_returns_no_isolation_by_default(self):
        from factory.isolation.none import NoIsolation
        with patch.dict(os.environ, {}, clear=False):
            # _MODE is read at import time; patch the module attribute directly
            import factory.isolation as iso_mod
            with patch.object(iso_mod, "_MODE", "none"):
                result = iso_mod.get_isolation()
        assert isinstance(result, NoIsolation)

    def test_returns_unix_user_when_configured(self):
        from factory.isolation.unix_user import UnixUserIsolation
        import factory.isolation as iso_mod
        with patch.object(iso_mod, "_MODE", "unix_user"):
            result = iso_mod.get_isolation()
        assert isinstance(result, UnixUserIsolation)


# ── Sandbox dispatcher ─────────────────────────────────────────────────────────

class TestSandboxDispatcher:
    def test_local_mode_routes_to_local_backend(self):
        import factory.agent_workspace.dispatcher as sb
        with patch.dict(os.environ, {"FACTORY_SANDBOX_MODE": "local"}), \
             patch("factory.agent_workspace.local.create_sandbox", return_value=(None, "/tmp/x/repo")):
            result = sb.create_sandbox(
                "https://github.com/org/repo", "main", {},
                image="software-factory-sandbox-dotnet:latest",
            )
        # Local backend returns None as container_id; result proves the local path was taken.
        assert result == (None, "/tmp/x/repo")

    def test_docker_mode_routes_to_docker_backend(self):
        import factory.agent_workspace.dispatcher as sb
        with patch.dict(os.environ, {"FACTORY_SANDBOX_MODE": "docker"}), \
             patch("factory.agent_workspace.docker.create_sandbox", return_value=("abc123", "/tmp/x/repo")):
            result = sb.create_sandbox(
                "https://github.com/org/repo", "main", {},
                image="software-factory-sandbox-dotnet:latest",
            )
        # Docker backend returns a container_id; result proves the docker path was taken.
        assert result == ("abc123", "/tmp/x/repo")

    def test_destroy_local_routes_correctly(self):
        import factory.agent_workspace.dispatcher as sb
        calls: list[tuple] = []
        with patch.dict(os.environ, {"FACTORY_SANDBOX_MODE": "local"}), \
             patch("factory.agent_workspace.local.destroy_sandbox", side_effect=lambda *a: calls.append(a)):
            sb.destroy_sandbox(None, "/tmp/x/repo")
        assert calls == [(None, "/tmp/x/repo")]

    def test_destroy_docker_routes_correctly(self):
        import factory.agent_workspace.dispatcher as sb
        calls: list[tuple] = []
        with patch.dict(os.environ, {"FACTORY_SANDBOX_MODE": "docker"}), \
             patch("factory.agent_workspace.docker.destroy_sandbox", side_effect=lambda *a: calls.append(a)):
            sb.destroy_sandbox("abc123", "/tmp/x/repo")
        assert calls == [("abc123", "/tmp/x/repo")]

    def test_sweep_local_routes_correctly(self):
        import factory.agent_workspace.dispatcher as sb
        calls: list[int] = []
        with patch.dict(os.environ, {"FACTORY_SANDBOX_MODE": "local"}), \
             patch("factory.agent_workspace.local.sweep_orphaned_sandboxes", side_effect=lambda: calls.append(1)):
            sb.sweep_orphaned_sandboxes()
        assert len(calls) == 1

    def test_exec_local_routes_correctly(self):
        import factory.agent_workspace.dispatcher as sb
        calls: list[tuple] = []
        expected = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        def capture(container_id, cmd, *, cwd):
            calls.append((container_id, cmd, cwd))
            return expected
        with patch.dict(os.environ, {"FACTORY_SANDBOX_MODE": "local"}), \
             patch("factory.agent_workspace.local.exec_in_sandbox", side_effect=capture):
            result = sb.exec_in_sandbox(None, ["ls"], cwd="/tmp")
        assert calls == [(None, ["ls"], "/tmp")]
        assert result.returncode == 0


# ── Local sandbox backend ──────────────────────────────────────────────────────

class TestSandboxLocal:
    def test_create_sandbox_returns_none_container_id(self, tmp_path):
        from factory.agent_workspace.local import create_sandbox
        with patch("factory.agent_workspace.local._clone_repo"), \
             patch("factory.agent_workspace.local._apply_isolation"), \
             patch("tempfile.mkdtemp", return_value=str(tmp_path)):
            container_id, workspace = create_sandbox(
                "https://github.com/org/repo", "main", {}
            )
        assert container_id is None
        assert workspace == str(tmp_path / "repo")

    def test_create_sandbox_forwards_output(self, tmp_path):
        from factory.agent_workspace.local import create_sandbox
        received = []
        with patch("factory.agent_workspace.local._clone_repo"), \
             patch("factory.agent_workspace.local._apply_isolation"), \
             patch("tempfile.mkdtemp", return_value=str(tmp_path)):
            create_sandbox(
                "https://github.com/org/repo", "main", {},
                on_output=received.append,
            )
        assert any("Cloning" in line for line in received)

    def test_clone_injects_token_into_url(self, tmp_path):
        from factory.agent_workspace.local import _clone_repo
        from factory.isolation.none import NoIsolation
        repo_dir = str(tmp_path / "repo")
        with patch("factory.isolation.get_isolation", return_value=NoIsolation()), \
             patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=[], returncode=0, stdout="", stderr=""
            )
            _clone_repo("https://github.com/org/repo", repo_dir, {"GITHUB_TOKEN": "tok123"}, None)
        cmd = mock_run.call_args[0][0]
        # cmd = ["git", "clone", "--depth=1", auth_url, repo_dir]
        assert "tok123@" in cmd[3]
        assert "github.com/org/repo" in cmd[3]

    def test_clone_works_without_token(self, tmp_path, monkeypatch):
        # "without token" has to be enforced, not assumed: a developer shell (or a
        # test that ran the worker's main(), which loads factory/.env) can carry a
        # GITHUB_TOKEN, and _clone_repo would then build an authenticated URL.
        # Deleting it here makes the precondition in the name real.
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        from factory.agent_workspace.local import _clone_repo
        from factory.isolation.none import NoIsolation
        repo_dir = str(tmp_path / "repo")
        with patch("factory.isolation.get_isolation", return_value=NoIsolation()), \
             patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
            _clone_repo("https://github.com/org/repo", repo_dir, {}, None)
        cmd = mock_run.call_args[0][0]
        # By identity, not position: the argv length shifts with FACTORY_CLONE_FILTER.
        assert "https://github.com/org/repo" in cmd

    def test_clone_raises_on_failure(self, tmp_path):
        from factory.agent_workspace.local import _clone_repo
        from factory.isolation.none import NoIsolation
        repo_dir = str(tmp_path / "repo")
        with patch("factory.isolation.get_isolation", return_value=NoIsolation()), \
             patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=[], returncode=128, stdout="", stderr="fatal: repo not found"
            )
            with pytest.raises(RuntimeError, match="git clone failed"):
                _clone_repo("https://github.com/org/repo", repo_dir, {}, None)

    def test_clone_strips_token_from_error_output(self, tmp_path):
        from factory.agent_workspace.local import _clone_repo
        from factory.isolation.none import NoIsolation
        repo_dir = str(tmp_path / "repo")
        lines_received = []
        with patch("factory.isolation.get_isolation", return_value=NoIsolation()), \
             patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="https://secret-token@github.com: 404"
            )
            with pytest.raises(RuntimeError) as exc_info:
                _clone_repo(
                    "https://github.com/org/repo", repo_dir,
                    {"GITHUB_TOKEN": "secret-token"},
                    on_output=lines_received.append,
                )
        assert "secret-token" not in str(exc_info.value)
        assert all("secret-token" not in line for line in lines_received)

    def test_destroy_removes_run_dir(self, tmp_path):
        from factory.agent_workspace.local import destroy_sandbox
        run_dir = tmp_path / "factory-abc"
        workspace = run_dir / "repo"
        workspace.mkdir(parents=True)
        with patch("factory.isolation.get_isolation") as mock_iso:
            mock_iso.return_value = MagicMock(cleanup_workspace=MagicMock())
            destroy_sandbox(None, str(workspace))
        assert not run_dir.exists()

    def test_exec_wraps_with_isolation(self, tmp_path):
        from factory.agent_workspace.local import exec_in_sandbox
        from factory.isolation.none import NoIsolation
        calls: list[tuple] = []
        def capture_run(cmd, **kwargs):
            calls.append((cmd, kwargs))
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="hello", stderr="")
        with patch("factory.isolation.get_isolation", return_value=NoIsolation()), \
             patch("subprocess.run", side_effect=capture_run):
            result = exec_in_sandbox(None, ["ls", "-la"], cwd=str(tmp_path))
        # NoIsolation passes the command through unchanged; output is from the subprocess call.
        assert result.returncode == 0
        assert calls[0][0] == ["ls", "-la"]
        assert calls[0][1]["cwd"] == str(tmp_path)

    def test_sweep_removes_stale_directories(self, tmp_path):
        from factory.agent_workspace.local import sweep_orphaned_sandboxes
        stale_dir = tmp_path / "factory-stale"
        stale_dir.mkdir()
        recent_dir = tmp_path / "factory-recent"
        recent_dir.mkdir()

        # Make stale_dir appear old
        old_time = time.time() - 90_000
        os.utime(stale_dir, (old_time, old_time))

        real_scandir = os.scandir
        with patch("factory.agent_workspace.local.os.scandir",
                   side_effect=lambda _: real_scandir(str(tmp_path))):
            sweep_orphaned_sandboxes()

        assert not stale_dir.exists()
        assert recent_dir.exists()

    def test_sweep_ignores_non_factory_dirs(self, tmp_path):
        from factory.agent_workspace.local import sweep_orphaned_sandboxes
        unrelated = tmp_path / "some-other-dir"
        unrelated.mkdir()
        old_time = time.time() - 90_000
        os.utime(unrelated, (old_time, old_time))

        real_scandir = os.scandir
        with patch("factory.agent_workspace.local.os.scandir",
                   side_effect=lambda _: real_scandir(str(tmp_path))):
            sweep_orphaned_sandboxes()

        assert unrelated.exists()


# ── runner.py networking rewrite ──────────────────────────────────────────────

class TestRewriteForDockerNetworking:
    def test_injects_default_langfuse_url_when_absent(self):
        from factory.workspace_prep import rewrite_for_docker_networking
        env = {}
        rewrite_for_docker_networking(env)
        assert env["LANGFUSE_BASE_URL"] == "http://host.docker.internal:3002"

    def test_replaces_localhost_in_existing_url(self):
        from factory.workspace_prep import rewrite_for_docker_networking
        env = {"LANGFUSE_HOST": "http://localhost:3002"}
        rewrite_for_docker_networking(env)
        assert "host.docker.internal" in env["LANGFUSE_HOST"]
        assert "localhost" not in env["LANGFUSE_HOST"]

    def test_replaces_127_0_0_1(self):
        from factory.workspace_prep import rewrite_for_docker_networking
        env = {"LANGFUSE_BASE_URL": "http://127.0.0.1:3002"}
        rewrite_for_docker_networking(env)
        assert "host.docker.internal" in env["LANGFUSE_BASE_URL"]


# ── Stack-to-image mapping ─────────────────────────────────────────────────────

class TestSandboxImageMapping:
    def test_dotnet_stack_returns_dotnet_image(self):
        from factory.agent_workspace.docker import _sandbox_image
        assert _sandbox_image("dotnet") == "software-factory-sandbox-dotnet:latest"

    def test_typescript_stack_returns_nextjs_image(self):
        # Tracker #61: `blueprints.stack` now carries the canonical stack
        # ("typescript"), not the blueprint identity ("typescript_builder").
        # See factory/stacks/_shared/canonical_stacks.py for the vocabulary
        # and docker.py's _STACK_IMAGES comment for the full evidence chain.
        from factory.agent_workspace.docker import _sandbox_image
        assert _sandbox_image("typescript") == "software-factory-sandbox-nextjs:latest"

    def test_none_stack_raises_rather_than_defaulting(self):
        # There is no default image. An absent stack used to return the dotnet
        # image, so a python run entered a dotnet toolchain and failed later as
        # apparent agent incompetence -- the provisioning error was over before
        # any symptom appeared.
        import pytest as _pytest
        from factory.agent_workspace.docker import _sandbox_image
        with _pytest.raises(ValueError):
            _sandbox_image(None)

    def test_unknown_stack_raises(self):
        # Superseded by test_sandbox_image_selection.py: an unmapped stack
        # used to silently run in the dotnet image (tracker #30). It now
        # raises loud instead of guessing an environment.
        from factory.agent_workspace.docker import _sandbox_image
        with pytest.raises(ValueError):
            _sandbox_image("rust")


# ── Stack threading through initialize_pipeline ───────────────────────────────

class TestInitializePipelineStack:
    def test_stack_passed_to_create_sandbox(self):
        """When ExecuteBlueprintInput has Stack='dotnet', create_sandbox receives
        the dotnet sandbox image."""
        from factory.agent_workspace.docker import _sandbox_image
        from unittest.mock import patch, MagicMock
        import factory.agent_workspace.dispatcher as sb

        expected_image = _sandbox_image("dotnet")

        with patch.dict(os.environ, {"FACTORY_SANDBOX_MODE": "docker"}), \
             patch("factory.agent_workspace.docker.create_sandbox", return_value=("abc123", "/tmp/x/repo")) as mock_fn:
            sb.create_sandbox("https://github.com/org/repo", "main", {}, image=expected_image)

        mock_fn.assert_called_once()
        assert mock_fn.call_args.kwargs.get("image") == expected_image or \
               mock_fn.call_args[1].get("image") == expected_image or \
               (len(mock_fn.call_args[0]) > 3 and mock_fn.call_args[0][3] == expected_image)


def test_compose_file_includes_run_id_label(tmp_path):
    """Sandbox containers must carry a factory.run_id label so the orphan
    sweeper can cross-reference them against the active-run registry."""
    from factory.agent_workspace.docker import _write_compose_file
    compose_path = _write_compose_file(
        str(tmp_path),
        image="software-factory-sandbox-dotnet:latest",
        env_vars={"REPO_URL": "https://example/test.git"},
        run_id="run-xyz-789",
    )
    content = open(compose_path).read()
    assert 'factory.sandbox: "true"' in content
    assert 'factory.run_id: "run-xyz-789"' in content


def test_compose_file_requires_run_id(tmp_path):
    """run_id is mandatory now that every sandbox carries an egress sidecar keyed
    by it (PH2). A missing run_id must fail loud rather than emit a degraded
    `egress-` sidecar or a 'factory.run_id: "None"' label leak."""
    import pytest
    from factory.agent_workspace.docker import _write_compose_file
    with pytest.raises(ValueError, match="run_id"):
        _write_compose_file(
            str(tmp_path),
            image="software-factory-sandbox-dotnet:latest",
            env_vars={"REPO_URL": "https://example/test.git"},
        )


def test_compose_file_escapes_run_id_with_quotes(tmp_path):
    """Run IDs are interpolated into YAML — defensive escaping prevents
    a malformed run_id from corrupting the compose file."""
    from factory.agent_workspace.docker import _write_compose_file
    compose_path = _write_compose_file(
        str(tmp_path),
        image="software-factory-sandbox-dotnet:latest",
        env_vars={"REPO_URL": "https://example/test.git"},
        run_id='run-"evil"',
    )
    content = open(compose_path).read()
    assert 'factory.run_id: "run-\\"evil\\""' in content
