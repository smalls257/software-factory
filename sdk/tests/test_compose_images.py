"""The build-profile services of docker-compose.yml are the single list of images
a Docker-mode run needs; the doctor probe and the dev build both read it."""
from pathlib import Path

import pytest

from factory_sdk.compose_images import ComposeUnreadable, build_profile_images, compose_file_from

FIXTURE = Path(__file__).parent / "fixtures" / "compose_with_build_profile.yml"
REPO_COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def test_only_build_profile_services_are_images_to_build():
    assert build_profile_images(FIXTURE) == {
        "fake-sandbox-alpha:latest": "sandbox-alpha",
        "fake-sandbox-beta:dev": "sandbox-beta",
        "fake-sidecar:dev": "sidecar"}


def test_the_real_compose_file_lists_the_sandboxes_and_the_egress_proxy():
    images = build_profile_images(REPO_COMPOSE)

    assert {"software-factory-sandbox-python:latest", "software-factory-sandbox-nextjs:latest",
            "software-factory-sandbox-dotnet:latest", "factory-egress-proxy:dev"} <= set(images)


def test_a_missing_compose_file_is_named(tmp_path):
    with pytest.raises(ComposeUnreadable, match="nope.yml"):
        build_profile_images(tmp_path / "nope.yml")


def test_a_compose_file_with_no_build_profile_is_an_error_not_an_empty_list(tmp_path):
    empty = tmp_path / "c.yml"
    empty.write_text("services:\n  api:\n    image: x\n")

    with pytest.raises(ComposeUnreadable, match="build"):
        build_profile_images(empty)


def test_compose_file_comes_from_the_environment_else_the_working_directory():
    assert compose_file_from({"FACTORY_COMPOSE_FILE": "/x/c.yml"}) == Path("/x/c.yml")
    assert compose_file_from({}) == Path("docker-compose.yml")
