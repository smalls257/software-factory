"""The e2e overlay must share no host port, bind mount, or role with the live stack.

Guards the Silent Fallback where a forgotten `!override` leaves the live port
published, so browser tests would quietly write to live data. Everything is
derived from the base file's own output; no port number is hardcoded.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from compose_env import required_stub_env

REPO = Path(__file__).resolve().parents[2]
# Variables the base file interpolates with no default; compose refuses to render without them.
REQUIRED_ENV = {
    "CONTEXT_SERVICE_API_KEY": "stub", "ORCHESTRATOR_API_KEY": "stub",
    "GITHUB_APP_PRIVATE_KEY_PATH": "/stub", "HOST_FACTORY_TMP": "/stub",
    "HOST_HOME": "/stub", "HOST_FACTORY_DIR": "/stub", "LLAMA_HOST_ALIAS": "llama:127.0.0.1", "LLAMA_CPP_URL": "http://llama:8081",
    "FACTORY_SECRETS_FILE": "/live/worker-secrets.env",
}

pytestmark = pytest.mark.skipif(
    shutil.which("docker") is None, reason="docker CLI is required to render compose config"
)


@pytest.fixture(scope="module")
def project_dir(tmp_path_factory) -> Path:
    # Copies keep `docker compose config` from needing the gitignored factory/.env
    # and give the bind-mount check a project directory that is not the live data.
    root = tmp_path_factory.mktemp("compose-project")
    (root / "factory").mkdir()
    (root / "factory" / ".env").write_text("")
    for name in ("docker-compose.yml", "docker-compose.e2e.yml"):
        shutil.copy(REPO / name, root / name)
    return root


def render(project_dir: Path, files: list[str]) -> dict:
    env = {**os.environ, **required_stub_env(), **REQUIRED_ENV}
    args = ["docker", "compose", "-p", "sf-e2e"]
    for name in files:
        args += ["-f", name]
    done = subprocess.run(
        args + ["config", "--format", "json"],
        cwd=project_dir, env=env, capture_output=True, text=True, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def published_ports(config: dict) -> set[str]:
    return {
        str(port["published"])
        for service in config["services"].values()
        for port in service.get("ports", [])
        if port.get("published")
    }


@pytest.fixture(scope="module")
def base(project_dir):
    return render(project_dir, ["docker-compose.yml"])


@pytest.fixture(scope="module")
def merged(project_dir):
    return render(project_dir, ["docker-compose.yml", "docker-compose.e2e.yml"])


def test_no_live_host_port_survives_the_merge(base, merged):
    shared = published_ports(base) & published_ports(merged)
    assert not shared, f"e2e stack still publishes live host ports: {sorted(shared)}"


def test_no_writable_bind_mount_of_project_paths(merged, project_dir):
    # Read-only mounts (./factory source) carry code, not state; a writable
    # one such as ./data/postgres is how live data would be shared.
    sources = [
        volume["source"]
        for service in merged["services"].values()
        for volume in service.get("volumes", [])
        if volume["type"] == "bind" and not volume.get("read_only")
    ]
    leaks = [src for src in sources if src.startswith(str(project_dir))]
    assert not leaks, f"e2e stack bind-mounts project paths: {leaks}"


def test_e2e_worker_never_mounts_the_live_secrets_file(merged):
    """The e2e overlay swaps in its own throwaway file, so live credentials cannot reach browser tests."""
    source = merged["secrets"]["factory_worker_secrets"]["file"]
    assert source == "/stub/e2e-worker-secrets.env"


def test_context_service_reports_the_e2e_role(merged):
    env = merged["services"]["context-service"]["environment"]
    assert env["FACTORY_STACK_ROLE"] == "e2e"


@pytest.mark.parametrize(
    "service", ["factory-worker", "orchestrator", "orchestrator-scheduler", "context-service"]
)
def test_every_container_launching_service_has_the_e2e_role(merged, service):
    # The label a service writes and the filter its sweep reads both come from
    # this variable; one service left on the default would sweep the live stack.
    env = merged["services"][service]["environment"]
    assert env["FACTORY_STACK_ROLE"] == "e2e", service


def run_stack_script(tmp_path: Path, shell_value: str | None, dotenv: str | None) -> tuple[int, str, str]:
    """Run `e2e-stack.sh status` with a stub `docker` that prints HOST_FACTORY_TMP."""
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(REPO / "scripts" / "e2e-stack.sh", root / "scripts" / "e2e-stack.sh")
    if dotenv is not None:
        (root / ".env").write_text(dotenv)
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    stub = stub_bin / "docker"
    stub.write_text('#!/bin/sh\necho "TMP=$HOST_FACTORY_TMP"\n')
    stub.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "HOST_FACTORY_TMP"}
    env["PATH"] = f"{stub_bin}{os.pathsep}{env['PATH']}"
    if shell_value is not None:
        env["HOST_FACTORY_TMP"] = shell_value
    done = subprocess.run(
        ["bash", str(root / "scripts" / "e2e-stack.sh"), "status"],
        env=env, capture_output=True, text=True, check=False,
    )
    return done.returncode, done.stdout, done.stderr


def test_script_derives_the_e2e_temp_folder_from_the_shell_value(tmp_path):
    live = tmp_path / "live-tmp"
    code, out, err = run_stack_script(tmp_path, str(live), dotenv="HOST_FACTORY_TMP=/ignored\n")
    assert code == 0, err
    assert f"TMP={live}-e2e" in out
    assert Path(f"{live}-e2e").is_dir()


def test_script_falls_back_to_the_root_dotenv(tmp_path):
    live = tmp_path / "dotenv-tmp"
    code, out, err = run_stack_script(tmp_path, None, dotenv=f"OTHER=1\nHOST_FACTORY_TMP={live}\n")
    assert code == 0, err
    assert f"TMP={live}-e2e" in out


def test_script_fails_clearly_without_a_live_temp_folder(tmp_path):
    code, _, err = run_stack_script(tmp_path, None, dotenv=None)
    assert code != 0
    assert "HOST_FACTORY_TMP is not set" in err


def test_down_only_looks_for_its_own_agent_containers(tmp_path):
    stub = tmp_path / "docker"
    stub.write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/calls\n[ "$1" = ps ] && echo abc123 || true\n')
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "HOST_FACTORY_TMP": str(tmp_path / "t")}
    subprocess.run(["bash", str(REPO / "scripts" / "e2e-stack.sh"), "down"], env=env, check=True, capture_output=True)
    calls = (tmp_path / "calls").read_text().splitlines()
    listings = [call for call in calls if call.startswith("ps ")]
    assert len(listings) == 2
    assert all("label=factory.stack=e2e" in call for call in listings)
    assert calls.count("rm -f -- abc123") == 2
