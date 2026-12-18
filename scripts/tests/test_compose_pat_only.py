"""A developer on a personal access token alone leaves every GitHub App path unset; compose must still be valid.

Guards a Paper Tiger: setup docs that say "no Apps needed" while `docker compose up` refuses to
start because a mount's source and target both expanded to nothing.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from compose_env import required_stub_env
import yaml

REPO = Path(__file__).resolve().parents[2]
APP_KEY_VARS = ("GITHUB_APP_PRIVATE_KEY_PATH", "REVIEWER_GITHUB_APP_PRIVATE_KEY_PATH")
_REFERENCE = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")


def _expand_with_nothing_set(text: str) -> str:
    return _REFERENCE.sub(lambda m: m.group(2) or "", text)


def _mounts_with_app_key_paths_unset() -> list[tuple[str, str]]:
    volumes = yaml.safe_load((REPO / "docker-compose.yml").read_text())["services"]["factory-worker"]["volumes"]
    mounts = []
    for entry in volumes:
        if any(name in entry for name in APP_KEY_VARS):
            source, target, *_ = _expand_with_nothing_set(entry).split(":")
            mounts.append((source, target))
    return mounts


def test_the_app_key_mounts_exist_for_every_app_key_variable():
    assert len(_mounts_with_app_key_paths_unset()) == len(APP_KEY_VARS)


def test_unset_app_key_paths_expand_to_a_real_source_and_a_target_of_their_own():
    mounts = _mounts_with_app_key_paths_unset()
    assert all(source and target.startswith("/") for source, target in mounts), mounts
    assert len({target for _, target in mounts}) == len(mounts), "two mounts would share one target"


def test_unset_app_key_paths_default_to_a_file_shipped_in_the_repo():
    for source, _ in _mounts_with_app_key_paths_unset():
        if source != "/dev/null":
            assert (REPO / source).is_file(), source


@pytest.mark.skipif(shutil.which("docker") is None, reason="needs the docker CLI to render the compose file")
def test_docker_compose_config_succeeds_with_the_app_settings_unset(tmp_path):
    # The copy gets the empty env file a fresh clone must create; rendering never opens the mounts.
    (tmp_path / "factory").mkdir()
    (tmp_path / "factory" / ".env").write_text("")
    shutil.copy(REPO / "docker-compose.yml", tmp_path / "docker-compose.yml")
    kept = {k: v for k, v in os.environ.items() if "GITHUB_APP" not in k}
    env = {**kept, **required_stub_env(), "HOST_FACTORY_TMP": "/tmp/factory", "HOST_FACTORY_DIR": "/tmp/factory", "LLAMA_HOST_ALIAS": "llama:127.0.0.1", "LLAMA_CPP_URL": "http://llama:8081",
           "FACTORY_SECRETS_FILE": "/tmp/factory/worker-secrets.env"}
    done = subprocess.run(
        ["docker", "compose", "-f", str(tmp_path / "docker-compose.yml"), "config", "--quiet"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr
