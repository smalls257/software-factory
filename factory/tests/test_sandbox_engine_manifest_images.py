"""Violation prevented: Forensic Coding and Silent Fallback. An image's label, its manifest file and
the pinned PI version must agree, because a worker trusts the label alone; and engine vendor names in Dockerfiles
and the manifest are refused by the semgrep rule FACTORY-ENGINE-R004 (ids are neutral; the binary name is registry data)."""
import json
import re
from pathlib import Path

import pytest

from factory.cycle_checkpoint import serializable_state
from factory.engines.toolchain import ENGINES_LABEL, parse_manifest
from factory.result import Ok
from factory.state import FactoryState

_DOCKER_DIR = Path(__file__).resolve().parents[1] / "docker"
_DOCKERFILES = sorted(_DOCKER_DIR.glob("Dockerfile.sandbox-*"))
_ENGINES_JSON = _DOCKER_DIR / "engines.json"


def _dockerfile_label(path: Path) -> dict:
    text = path.read_text()
    arg = re.search(r"^ARG ENGINES_MANIFEST='(.+)'$", text, re.M)
    assert arg, f"{path.name} has no ENGINES_MANIFEST"
    assert re.search(rf"^LABEL {re.escape(ENGINES_LABEL)}=\$ENGINES_MANIFEST$", text, re.M)
    assert "> /etc/factory/engines.json" in text
    return json.loads(arg.group(1))


def _analysis_python(path: Path) -> str:
    return re.search(r"^ENV FACTORY_ANALYSIS_PYTHON=(\S+)$", path.read_text(), re.M).group(1)


def test_there_are_sandbox_dockerfiles_to_check():
    assert len(_DOCKERFILES) >= 3


@pytest.mark.parametrize("dockerfile", _DOCKERFILES, ids=lambda p: p.name)
def test_label_equals_the_manifest_file_and_declares_exactly_pi(dockerfile):
    label = _dockerfile_label(dockerfile)
    shared = json.loads(_ENGINES_JSON.read_text())
    # The interpreter differs per base image; everything else must be the one shared file.
    assert label == {**shared, "analysis_python": _analysis_python(dockerfile)}
    assert set(label["engines"]) == {"pi"}
    assert isinstance(parse_manifest(json.dumps(label)), Ok)


def test_the_manifest_pi_version_is_the_pinned_one():
    pinned = (_DOCKER_DIR / "PI_VERSION").read_text().strip()
    assert json.loads(_ENGINES_JSON.read_text())["engines"]["pi"]["version"] == pinned


def test_the_toolchain_is_not_written_to_checkpoints():
    state = FactoryState(workspace="/w", container_id="c")
    state = state.model_copy(update={"engine_toolchains": {"pi": {"version": "1", "home": "/h", "artifact_root": "/a"}}})
    assert "engine_toolchains" not in serializable_state(state)


def test_docker_image_inspect_lives_only_in_the_docker_driver():
    root = Path(__file__).resolve().parents[1]
    offenders = [
        str(p.relative_to(root)) for p in root.rglob("*.py")
        if "tests" not in p.parts and p.name != "docker.py" and '"image", "inspect"' in p.read_text()
    ]
    assert offenders == []
