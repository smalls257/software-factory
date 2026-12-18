"""WP3-D: the adapter path the runner passes to `-e` exists in the sandbox image and pi accepts it with discovery off."""

import shutil
import subprocess

import pytest

from pathlib import Path

from factory.engines.toolchain import parse_manifest
from factory.result import Ok

pytestmark = pytest.mark.integration
_IMAGE = "software-factory-sandbox-python:latest"


def _adapter_path_the_image_declares() -> str:
    match parse_manifest((Path(__file__).parents[1] / "docker" / "engines.json").read_text()):
        case Ok(manifest):
            return manifest.engines["pi"].mcp_adapter
    raise AssertionError("the image's engine manifest must parse")


_DEFAULT_MCP_ADAPTER_PATH = _adapter_path_the_image_declares()


def _docker_run(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", "run", "--rm", "--entrypoint", argv[0], _IMAGE, *argv[1:]],
                          capture_output=True, text=True, timeout=120)


@pytest.fixture(scope="module", autouse=True)
def _sandbox_image_available():
    if shutil.which("docker") is None:
        pytest.skip("docker not available")
    if subprocess.run(["docker", "image", "inspect", _IMAGE], capture_output=True).returncode != 0:
        pytest.skip(f"{_IMAGE} not built")


def test_the_adapter_entry_point_exists_at_the_path_the_runner_passes():
    result = _docker_run("test", "-f", _DEFAULT_MCP_ADAPTER_PATH)

    assert result.returncode == 0, result.stderr


def test_the_adapter_registers_the_gateway_tool_the_runner_allows():
    result = _docker_run("grep", "-n", 'name: "mcp"', _DEFAULT_MCP_ADAPTER_PATH)

    assert result.returncode == 0, "adapter no longer registers a tool named mcp"


def test_pi_accepts_explicit_extension_and_skill_flags_with_discovery_off():
    result = _docker_run("pi", "--no-extensions", "-e", _DEFAULT_MCP_ADAPTER_PATH, "--skill", "/tmp", "--version")

    assert result.returncode == 0, result.stderr
