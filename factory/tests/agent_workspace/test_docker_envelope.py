"""Pure-function tests over the live sandbox security envelope.

These assert the compose-generation and exec-timeout behaviour ported from
sandbox/runtime.py onto agent_workspace/docker.py (PH2). Docker-backed checks
live in test_envelope_integration.py.
"""
import subprocess
from unittest.mock import patch

import pytest

from factory.agent_workspace import docker as d


def test_exec_in_sandbox_kills_and_returns_124_on_timeout():
    calls = []

    def fake_run(cmd, *a, **kw):
        calls.append((cmd, kw))
        # The exec that carries a timeout is the node command; simulate a hang.
        if "pkill" not in cmd and kw.get("timeout") is not None:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw["timeout"])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    with patch.object(d.subprocess, "run", side_effect=fake_run):
        result = d.exec_in_sandbox("container123", ["sleep", "999"])

    assert result.returncode == 124
    # A pkill exec must have been issued against the container to reap the runaway.
    assert any("pkill" in c for c, _ in calls), "expected a pkill reap exec"


def test_compose_uses_internal_network_not_shared():
    import tempfile, os
    run_dir = tempfile.mkdtemp(prefix="factory-test-")
    os.makedirs(os.path.join(run_dir, "repo"))
    path = d._write_compose_file(run_dir, "img:latest", {"FOO": "bar"}, run_id="r1")
    yaml = open(path).read()
    # The shared, externally-routable network join must be gone.
    assert "software-factory_default" not in yaml
    assert "external: true" not in yaml
    # A per-run internal network must be declared and attached.
    assert "internal: true" in yaml
    assert "sandbox_internal" in yaml


def test_compose_wires_egress_sidecar_and_proxy_env():
    import tempfile, os
    run_dir = tempfile.mkdtemp(prefix="factory-test-")
    os.makedirs(os.path.join(run_dir, "repo"))
    path = d._write_compose_file(
        run_dir, "img:latest", {"FOO": "bar"},
        run_id="r1", egress_allowlist=["example.com"],
    )
    yaml = open(path).read()
    # A sidecar service on the internal net, bridging to an external egress net.
    assert "egress-proxy" in yaml
    assert "factory-egress-proxy:dev" in yaml
    # The sandbox is pointed at the sidecar for all egress.
    assert "HTTP_PROXY:" in yaml and "egress-r1:8888" in yaml
    assert "HTTPS_PROXY:" in yaml
    # The allowlist file is generated (default hosts + the extra domain).
    # Entries are anchored regexes, not bare hostnames: an unanchored
    # "example.com" would also match "evil-example.com.attacker.net", so the
    # anchoring is the security property and the assertion must pin it.
    allow = open(os.path.join(run_dir, "egress", "allowlist")).read()
    assert all(rf"^(https?://)?{host}(:(80|443))?(/|$)" in allow for host in (r"api\.github\.com", r"example\.com"))
    # context-service must NOT be reachable from the hardened sandbox.
    assert "context-service" not in allow


def test_compose_sets_kernel_envelope_flags():
    import tempfile, os
    run_dir = tempfile.mkdtemp(prefix="factory-test-")
    os.makedirs(os.path.join(run_dir, "repo"))
    path = d._write_compose_file(run_dir, "img:latest", {"FOO": "bar"}, run_id="r1", egress_allowlist=[])
    yaml = open(path).read()
    assert "cap_drop:" in yaml and "- ALL" in yaml
    assert "read_only: true" in yaml
    # pids limit lives under deploy.resources.limits (compose v2 rejects a
    # service-level pids_limit alongside a deploy block); same PidsLimit=256.
    assert "pids: 256" in yaml
    assert "no-new-privileges:true" in yaml
    assert "/tmp:size=512m" in yaml


def test_extra_hosts_pin_the_provider_alias_on_the_sidecar_not_the_sandbox(monkeypatch):
    """The alias must land on the egress sidecar, which is the only container
    that resolves an outbound name — the sandbox is on an `internal: true`
    network and can never use a hosts entry.

    Regression for the live acceptance failure: LAN DNS answered the provider
    host with a stale lease, the sidecar had no pinned alias, tinyproxy 500'd
    after a 75s connect hang, and the agent reported only "Connection error."
    with zero tokens while the provider was up and 12ms away.
    """
    import tempfile, os
    monkeypatch.setenv("EGRESS_EXTRA_HOSTS", "provider.example:10.0.0.5")
    run_dir = tempfile.mkdtemp(prefix="factory-test-")
    os.makedirs(os.path.join(run_dir, "repo"))
    path = d._write_compose_file(run_dir, "img:latest", {"FOO": "bar"}, run_id="r1", egress_allowlist=[])
    yaml = open(path).read()

    assert "provider.example:10.0.0.5" in yaml
    # Parsed, not split on a service header: "egress-proxy:" also appears inside
    # the sandbox's depends_on, and a text split silently reads the wrong block.
    import yaml as yamllib
    services = yamllib.safe_load(yaml)["services"]
    assert "extra_hosts" not in services["sandbox"]
    assert services["egress-proxy"]["extra_hosts"] == ["provider.example:10.0.0.5", "host.docker.internal:host-gateway"]


def test_the_sidecar_resolves_the_docker_host_even_with_no_alias_configured(monkeypatch):
    """A provider at http://host.docker.internal:<port> must be reachable from a run, as it is from the registry."""
    import tempfile, os
    import yaml as yamllib
    monkeypatch.delenv("EGRESS_EXTRA_HOSTS", raising=False)
    run_dir = tempfile.mkdtemp(prefix="factory-test-")
    os.makedirs(os.path.join(run_dir, "repo"))
    path = d._write_compose_file(run_dir, "img:latest", {"FOO": "bar"}, run_id="r1", egress_allowlist=[])

    services = yamllib.safe_load(open(path).read())["services"]
    assert services["egress-proxy"]["extra_hosts"] == ["host.docker.internal:host-gateway"]
    assert "extra_hosts" not in services["sandbox"]


def test_an_alias_that_already_names_the_docker_host_is_not_duplicated(monkeypatch):
    import tempfile, os
    import yaml as yamllib
    monkeypatch.setenv("EGRESS_EXTRA_HOSTS", "host.docker.internal:10.0.0.9")
    run_dir = tempfile.mkdtemp(prefix="factory-test-")
    os.makedirs(os.path.join(run_dir, "repo"))
    path = d._write_compose_file(run_dir, "img:latest", {"FOO": "bar"}, run_id="r1", egress_allowlist=[])

    assert yamllib.safe_load(open(path).read())["services"]["egress-proxy"]["extra_hosts"] == ["host.docker.internal:10.0.0.9"]


# ── The sandbox cannot start before the proxy it is required to use ────────────
#
# The sandbox's entrypoint runs `git clone` through http_proxy=egress-<run_id>
# as its very first act. Compose starts services in parallel, so with no
# declared dependency the clone raced the sidecar's DNS registration: won the
# race, green run; lost it, `Could not resolve proxy` and exit 128 one second
# in. Measured on live acceptance runs -- one succeeded, four died, same code.
# The ordering is a real requirement, so the compose file has to state it.


def _egress_compose(run_id: str = "r1") -> str:
    import tempfile, os
    run_dir = tempfile.mkdtemp(prefix="factory-test-")
    os.makedirs(os.path.join(run_dir, "repo"))
    path = d._write_compose_file(
        run_dir, "img:latest", {"FOO": "bar"}, run_id=run_id, egress_allowlist=[],
    )
    return open(path).read()


def test_sandbox_declares_its_dependency_on_the_egress_sidecar():
    import yaml as yamllib
    parsed = yamllib.safe_load(_egress_compose())
    assert "egress-proxy" in parsed["services"]["sandbox"].get("depends_on", {}), \
        "an undeclared start-order requirement is a race, not a guarantee"


def test_the_sandbox_waits_for_a_proxy_that_is_actually_listening():
    """Started is not the same as serving.

    A resolvable name whose port is not yet bound turns "could not resolve
    proxy" into "connection refused" -- the same failed run wearing a different
    error. Only a healthcheck on the listening port closes both."""
    import yaml as yamllib
    parsed = yamllib.safe_load(_egress_compose())
    assert parsed["services"]["sandbox"]["depends_on"]["egress-proxy"]["condition"] == "service_healthy"
    healthcheck = parsed["services"]["egress-proxy"]["healthcheck"]
    assert "8888" in " ".join(healthcheck["test"]), "the check must prove the proxy port is bound"


@pytest.mark.parametrize("stack, registry", [
    ("python", "pypi.org"), ("dotnet", "api.nuget.org"), ("typescript", "registry.npmjs.org"), ("go", "proxy.golang.org"),
])
def test_every_stack_can_reach_its_package_registry(stack, registry):
    from factory.sandbox.egress_proxy import DEFAULT_ALLOWLIST

    assert registry in DEFAULT_ALLOWLIST, f"{stack} checks install packages first, and would all fail"


def test_the_python_environment_is_writable_and_removed_with_the_sandbox(tmp_path):
    (tmp_path / "repo").mkdir()
    compose = open(d._write_compose_file(str(tmp_path), "img:latest", {}, run_id="r1", egress_allowlist=[])).read()
    commands = []
    with patch.object(d.subprocess, "run", side_effect=lambda cmd, **_: commands.append(cmd)):
        d._compose_down("p", "f")

    assert "read_only: true" in compose and "      - /opt/agent-venv\n" in compose
    assert "-v" in commands[0]


def test_the_sandbox_repo_dir_is_writable_by_any_image_user_but_only_reachable_through_a_private_run_dir(tmp_path):
    import os
    import stat
    import tempfile

    run_dir = tempfile.mkdtemp(prefix="factory-", dir=tmp_path)
    repo_dir = d._make_repo_dir(run_dir)

    assert stat.S_IMODE(os.stat(repo_dir).st_mode) == 0o777
    assert stat.S_IMODE(os.stat(run_dir).st_mode) == 0o700


def test_compose_trusts_the_workspace_for_every_git_command_in_the_sandbox(tmp_path):
    run_dir = str(tmp_path)
    path = d._write_compose_file(run_dir, "img:latest", {"FOO": "bar"}, run_id="r1")
    rendered = open(path).read()

    assert 'GIT_CONFIG_COUNT: "1"' in rendered
    assert 'GIT_CONFIG_KEY_0: "safe.directory"' in rendered
    assert f'GIT_CONFIG_VALUE_0: "{d.CONTAINER_WORKSPACE}"' in rendered


def test_the_clone_sentinel_is_the_path_the_entrypoint_writes_and_git_never_tracks():
    from pathlib import Path

    entrypoint = (Path(d.__file__).parents[1] / "docker" / "entrypoint.sh").read_text()
    assert f"touch {d.CLONE_SENTINEL}\n" in entrypoint
    assert d.CLONE_SENTINEL.startswith(f"{d.CONTAINER_WORKSPACE}/.git/")
