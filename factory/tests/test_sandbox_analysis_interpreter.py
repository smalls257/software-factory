"""Each sandbox image names the interpreter the quality analysis runs on
(FACTORY_ANALYSIS_PYTHON), and installs the analysers and factory_sdk into
exactly that interpreter.

The analysis used to run as bare `python3`, resolved via PATH at exec time.
The python and dotnet images put /opt/agent-venv/bin first on PATH, and that
isolated venv has neither lizard nor factory_sdk -- so the analysis could
not run there (before analysers were required, it silently "passed")."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

import yaml

from factory.stacks._shared.canonical_stacks import stack_images

_REPO = Path(__file__).resolve().parents[2]
_INTERPRETER_VAR = "FACTORY_ANALYSIS_PYTHON"


def _sandbox_dockerfiles() -> dict[str, Path]:
    """Sandbox image -> the Dockerfile that builds it, for every image the
    dispatcher can pick (stack_images(), the registry _sandbox_image uses), so a
    new stack's image is checked without editing this test."""
    services = yaml.safe_load((_REPO / "docker-compose.yml").read_text())["services"]
    built = {svc["image"]: _REPO / svc["build"]["dockerfile"]
             for svc in services.values() if "image" in svc and isinstance(svc.get("build"), dict)}
    images = set(stack_images().values())
    unbuilt = sorted(images - built.keys())
    assert not unbuilt, f"sandbox images with no build in docker-compose.yml: {unbuilt}"
    return {image: built[image] for image in sorted(images)}


_SANDBOXES = sorted(_sandbox_dockerfiles().values(), key=str)


def test_every_registered_sandbox_image_is_checked():
    assert {p.name for p in _SANDBOXES} >= {
        "Dockerfile.sandbox-dotnet", "Dockerfile.sandbox-nextjs", "Dockerfile.sandbox-python"}
    assert len(_SANDBOXES) == len(set(stack_images().values()))


def _instructions(dockerfile: Path) -> list[str]:
    """Instructions with continuations joined; comments are not instructions."""
    lines = [line for line in dockerfile.read_text().splitlines() if not line.lstrip().startswith("#")]
    return "\n".join(lines).replace("\\\n", " ").splitlines()


def _declared_interpreter(lines: list[str]) -> str:
    declared = [m.group(1) for line in lines
                if (m := re.match(rf'\s*ENV\s+{_INTERPRETER_VAR}[= ]"?([^"\s]+)"?', line))]
    assert len(declared) == 1, f"{_INTERPRETER_VAR} must be declared exactly once, got {declared}"
    return declared[0]


def _pip_targets(lines: list[str], package: str) -> list[str]:
    """Interpreters whose `-m pip install` line installs `package`."""
    targets = []
    for line in lines:
        for command in re.split(r"&&|;", line):
            words = shlex.split(command.replace("RUN ", "", 1)) if "pip install" in command else []
            if words and "-m" in words and (package in words or _requirements_name(words, package)):
                targets.append(words[words.index("-m") - 1])
    return targets


def _requirements_name(words: list[str], package: str) -> bool:
    """True when a `-r <file>` in the install names `package`: images install pinned requirements files (F-19)."""
    files = [words[i + 1] for i, word in enumerate(words[:-1]) if word == "-r"]
    pinned = [line.split("==")[0] for name in files
              for line in (_REPO / "factory/docker" / Path(name).name).read_text().splitlines()]
    return package in pinned


@pytest.mark.parametrize("dockerfile", _SANDBOXES, ids=lambda p: p.name)
def test_the_declared_interpreter_is_a_system_python_not_the_agent_venv(dockerfile):
    interpreter = _declared_interpreter(_instructions(dockerfile))
    assert interpreter.startswith("/") and "agent-venv" not in interpreter, interpreter


@pytest.mark.parametrize("dockerfile", _SANDBOXES, ids=lambda p: p.name)
@pytest.mark.parametrize("package", ["lizard", "multimetric", "/opt/factory_sdk"])
def test_the_analysers_and_sdk_install_into_the_declared_interpreter(dockerfile, package):
    lines = _instructions(dockerfile)
    _declared_interpreter(lines)
    targets = _pip_targets(lines, package)
    assert targets, f"{dockerfile} never installs {package}"
    assert set(targets) == {f"${{{_INTERPRETER_VAR}}}"}, (
        f"{dockerfile} installs {package} via {targets}, not ${{{_INTERPRETER_VAR}}}")


@pytest.mark.parametrize("dockerfile", _SANDBOXES, ids=lambda p: p.name)
def test_the_interpreter_is_declared_before_it_is_used(dockerfile):
    lines = _instructions(dockerfile)
    declared_at = next(i for i, line in enumerate(lines) if re.match(rf"\s*ENV\s+{_INTERPRETER_VAR}", line))
    first_use = next(i for i, line in enumerate(lines) if f"${{{_INTERPRETER_VAR}}}" in line)
    assert declared_at < first_use
