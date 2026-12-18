"""A fresh clone's .env is .env.example (or `factory init` filling it in place); compose must accept it as shipped.

Guards a Paper Tiger: the template's LLAMA_HOST_ALIAS repeated a host the compose file already maps,
and `factory dev` died at "extra_hosts must be a mapping" before building anything.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

from compose_env import env_example_as_init_fills_it

REPO = Path(__file__).resolve().parents[2]


def _render(tmp_path, env_text: str) -> subprocess.CompletedProcess:
    shutil.copy(REPO / "docker-compose.yml", tmp_path / "docker-compose.yml")
    (tmp_path / ".env").write_text(env_text)
    (tmp_path / "factory").mkdir(exist_ok=True)
    (tmp_path / "factory" / ".env").write_text("")
    return subprocess.run(
        ["docker", "compose", "-f", str(tmp_path / "docker-compose.yml"), "config", "--quiet"],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
    )


needs_docker = pytest.mark.skipif(shutil.which("docker") is None, reason="needs the docker CLI to render the compose file")


@needs_docker
def test_docker_compose_config_accepts_the_env_example_once_init_has_filled_it(tmp_path):
    done = _render(tmp_path, env_example_as_init_fills_it())
    assert done.returncode == 0, done.stderr


@needs_docker
def test_docker_compose_refuses_the_env_example_before_init_has_filled_it(tmp_path):
    done = _render(tmp_path, (REPO / ".env.example").read_text())
    assert done.returncode != 0 and "factory init" in done.stderr
