"""pi.py reaches its sandbox only through the agent_workspace port.

The Buffer leak: pi.py used to build `docker exec` argv itself, so a sandbox
that is not a local container (a Codespace) could never host an agent. The
source-level test pins that leak shut; the behavioral tests pin the port calls.
"""

from __future__ import annotations

import importlib
import inspect
from pathlib import Path

from factory import agent_workspace
import pytest

from factory.agents.backends import _pi_workspace, pi
from factory.tests._engine_toolchains import PI_TOOLCHAIN


def _pi_modules():
    package = Path(pi.__file__).parent
    return [importlib.import_module(f"factory.agents.backends.{p.stem}") for p in sorted(package.glob("*pi*.py"))
            if p.stem == "pi" or p.stem.startswith("_pi_")]


def test_pi_module_has_no_container_cli_literals():
    # The backend is split across sibling modules; a literal in any of them is the same leak.
    source = "".join(inspect.getsource(module) for module in _pi_modules())
    assert '"docker"' not in source
    assert '"exec"' not in source
    assert "host.docker.internal" not in source


def test_container_cmd_is_the_ports_interactive_argv(monkeypatch):
    seen = {}

    def fake_argv(sandbox_id, cmd, env, cwd, isolation=None):
        seen.update(sandbox_id=sandbox_id, cmd=cmd, env=env, cwd=cwd)
        return ["transport", *cmd]

    monkeypatch.setattr(agent_workspace, "interactive_argv", fake_argv)

    argv = pi._container_cmd("cs-1", {"PI_MODEL": "m", "SECRET_UNLISTED": "x"}, system="be brief")

    assert argv[0] == "transport"
    assert seen["cmd"] == ["pi", "--mode", "rpc", "--no-session", "--system-prompt", "be brief"]
    assert seen["env"] == {"PI_MODEL": "m"}  # only forwarded keys cross the boundary
    assert seen["cwd"] == pi.CONTAINER_WORKSPACE


def test_provider_url_keys_are_forwarded_so_a_transport_can_tunnel_to_them():
    assert {"PI_BASE_URL", "OPENAI_BASE_URL", "OPENAI_HOST"} <= pi._FORWARDED_KEYS


def test_write_pi_config_writes_through_the_port_with_the_sandbox_reachable_url(monkeypatch):
    writes = {}
    monkeypatch.setattr(agent_workspace, "write_sandbox_file",
                        lambda sid, path, content: writes.__setitem__(path, (sid, content)))
    monkeypatch.setattr(agent_workspace, "host_url_for_sandbox", lambda url: "http://reachable:9/v1")
    env = {"OPENAI_API_KEY": "k", "PI_BASE_URL": "http://localhost:9/v1", "PI_MODEL": "m"}

    cleanup = pi._write_pi_config("cs-1", "/ignored", env, PI_TOOLCHAIN)

    path = f"{PI_TOOLCHAIN.home}/.pi/agent/models.json"
    assert cleanup.host_paths == []
    assert writes[path][0] == "cs-1"
    assert "http://reachable:9/v1" in writes[path][1]
    assert "localhost" not in writes[path][1]


def test_a_sandboxed_pi_run_without_the_toolchain_stops_instead_of_guessing_a_home():
    env = {"OPENAI_API_KEY": "k", "PI_BASE_URL": "http://localhost:9/v1", "PI_MODEL": "m"}

    with pytest.raises(RuntimeError, match="needs the run's toolchain"):
        pi._write_pi_config("cs-1", "/ignored", env)


def test_format_process_for_log_redacts_env_carried_in_a_shell_string():
    argv = ["x", "ssh", "cd /w && exec env OPENAI_API_KEY=sk-live PI_MODEL=m pi --mode rpc"]
    rendered = pi.format_process_for_log(argv)
    assert "sk-live" not in rendered
    assert "OPENAI_API_KEY=<redacted>" in rendered


def test_bash_bounds_reach_the_sandbox_so_the_bounded_bash_extension_loads():
    """Without them engine_tools.ts refuses to load and pi keeps its own unbounded bash."""
    from factory.engines.bash_bounds import bash_bounds_env

    assert set(bash_bounds_env()) <= pi._FORWARDED_KEYS


def test_a_missing_extension_file_stops_the_launch(monkeypatch):
    """pi skips a missing -e path silently; a tmpfs over /home hid the adapter and the agent had no submit tool."""
    import types
    import pytest

    present = {"/opt/factory_pkg/factory/extensions/src/engine_tools.ts"}
    monkeypatch.setattr(_pi_workspace.agent_workspace, "exec_in_sandbox",
                        lambda _cid, argv, **_kw: types.SimpleNamespace(returncode=0 if argv[-1] in present else 1))
    flags = ["--no-extensions", "-e", "/opt/factory_pkg/factory/extensions/src/engine_tools.ts",
             "-e", "/hidden/by/tmpfs/adapter.ts", "--tools", "read"]
    with pytest.raises(pi.PIExtensionNotLoaded, match="/hidden/by/tmpfs/adapter.ts"):
        pi._require_extensions_present("cid", flags)
    pi._require_extensions_present("cid", flags[:3])


def test_no_declared_engine_file_sits_under_a_mount_the_envelope_hides():
    """The envelope mounts tmpfs over /home and /root; an adapter installed there vanished at run time."""
    import json
    import re
    from pathlib import Path
    from factory.agent_workspace._envelope import BUILD_CACHE_TMPFS

    hidden = [mount.split(":")[0] for mount in BUILD_CACHE_TMPFS]
    docker_dir = Path(pi.__file__).resolve().parents[2] / "docker"
    manifests = [json.loads((docker_dir / "engines.json").read_text())] + [
        json.loads(m.group(1)) for f in docker_dir.glob("Dockerfile.sandbox-*")
        for m in [re.search(r"ARG ENGINES_MANIFEST='(.+)'", f.read_text())] if m]
    adapters = [engine["mcp_adapter"] for manifest in manifests for engine in manifest["engines"].values()
                if engine.get("mcp_adapter")]
    assert len(adapters) == 4
    assert not [a for a in adapters if any(a == h or a.startswith(h + "/") for h in hidden)]


def test_the_local_driver_offers_pi_the_adapter_the_host_declares(monkeypatch):
    """Without it a local pi plan that submits through the shared server is refused."""
    from factory.agent_workspace import local

    monkeypatch.setattr(local.shutil, "which", lambda _b: "/usr/bin/x")
    monkeypatch.setenv(local.PI_MCP_ADAPTER_ENV, "/opt/adapter/index.ts")
    support = local.engine_support(None, {"pi": "pi", "cli": "cli-engine"}).value
    assert support.toolchains["pi"].mcp_adapter == "/opt/adapter/index.ts"
    assert support.toolchains["cli"].mcp_adapter is None
    monkeypatch.delenv(local.PI_MCP_ADAPTER_ENV)
    assert local.engine_support(None, {"pi": "pi"}).value.toolchains["pi"].mcp_adapter is None
