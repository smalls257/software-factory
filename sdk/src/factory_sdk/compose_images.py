"""The images a Docker-mode run needs, read from docker-compose.yml.

Services under `profiles: [build]` are the ones `docker compose up` never builds.
The doctor probe and the `factory dev` build both read this one list, so an image
added to the compose file cannot be built but unchecked, or checked but unbuilt.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import yaml

BUILD_PROFILE = "build"


class ComposeUnreadable(Exception):
    """The compose file cannot say which images to build; the message names why."""


def compose_file_from(env: Mapping[str, str]) -> Path:
    """`factory dev` shells out to `docker compose` in the working directory, so default to its file."""
    return Path(env.get("FACTORY_COMPOSE_FILE") or "docker-compose.yml")


def build_profile_images(compose_file: Path) -> dict[str, str]:
    """{image tag: compose service} for every service under the build profile."""
    services = _read_services(compose_file)
    images = {svc["image"]: name for name, svc in services.items()
              if BUILD_PROFILE in (svc.get("profiles") or []) and svc.get("image")}
    if not images:
        raise ComposeUnreadable(f"{compose_file} has no service with an image under profile '{BUILD_PROFILE}'")
    return images


def _read_services(compose_file: Path) -> dict:
    try:
        return yaml.safe_load(compose_file.read_text())["services"]
    except OSError as exc:
        raise ComposeUnreadable(f"cannot read {compose_file}: {exc.strerror}; run from the repo root or set FACTORY_COMPOSE_FILE") from exc
    except (yaml.YAMLError, KeyError, TypeError) as exc:
        raise ComposeUnreadable(f"{compose_file} is not a compose file with services: {exc}") from exc
