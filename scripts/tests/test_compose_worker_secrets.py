"""The worker mounts its secret values as a file; no other service or image carries them.

Violation prevented: Infected Core in the deployment. `env_file:` would copy every value into the
worker's os.environ (and from there into agent nodes), and a secrets file inside the repo tree
would be copied by `COPY .` into an image layer. Rendering the real compose file is the only
check that cannot drift from what `docker compose up` does.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from compose_env import env_example_as_init_fills_it

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs the docker CLI to render compose")


def _rendered_config(tmp_path: Path) -> dict:
    shutil.copy(REPO / "docker-compose.yml", tmp_path / "docker-compose.yml")
    (tmp_path / ".env").write_text(env_example_as_init_fills_it())
    (tmp_path / "factory").mkdir()
    (tmp_path / "factory" / ".env").write_text("")
    done = subprocess.run(
        ["docker", "compose", "-f", str(tmp_path / "docker-compose.yml"), "config", "--format", "json"],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_worker_mounts_the_secrets_file_and_has_a_stable_id(tmp_path):
    config = _rendered_config(tmp_path)
    worker = config["services"]["factory-worker"]
    assert [entry["source"] for entry in worker["secrets"]] == ["factory_worker_secrets"]
    assert worker["environment"]["FACTORY_WORKER_ID"] == "factory-worker-1"


def test_worker_environment_carries_no_model_key(tmp_path):
    worker = _rendered_config(tmp_path)["services"]["factory-worker"]
    assert "MODEL_API_KEY" not in worker["environment"]


def test_only_the_worker_mounts_worker_secrets(tmp_path):
    config = _rendered_config(tmp_path)
    mounting = {name for name, svc in config["services"].items() if svc.get("secrets")}
    assert mounting == {"factory-worker"}


def test_context_service_receives_the_registry_token_by_env(tmp_path):
    context_service = _rendered_config(tmp_path)["services"]["context-service"]
    assert "REGISTRY_GITHUB_TOKEN" in context_service["environment"]


def test_env_example_secrets_file_lives_outside_the_repo_tree():
    line = next(l for l in (REPO / ".env.example").read_text().splitlines() if l.startswith("FACTORY_SECRETS_FILE="))
    path = Path(line.split("=", 1)[1]).expanduser()
    assert path.is_absolute() and REPO not in path.parents


def test_compose_refuses_to_render_without_a_secrets_file_path(tmp_path):
    shutil.copy(REPO / "docker-compose.yml", tmp_path / "docker-compose.yml")
    env_without_path = [l for l in env_example_as_init_fills_it().splitlines()
                        if not l.startswith("FACTORY_SECRETS_FILE=")]
    (tmp_path / ".env").write_text("\n".join(env_without_path) + "\n")
    (tmp_path / "factory").mkdir()
    (tmp_path / "factory" / ".env").write_text("")
    done = subprocess.run(["docker", "compose", "-f", str(tmp_path / "docker-compose.yml"), "config", "--quiet"],
                          cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert done.returncode != 0 and "FACTORY_SECRETS_FILE" in done.stderr
