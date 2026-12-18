"""Print the factory-worker image's pip requirements, derived from pyproject.

The worker image installs `[project].dependencies` from pyproject as the single
source of truth; an inline list in the Dockerfile drifted and shipped an image
missing modules the worker imports at runtime. `factory-sdk` is skipped because
the image installs it from the repo's sdk/ directory.

Stdlib only: it runs in the bare base image before anything is installed.
Usage: python image_requirements.py <path/to/pyproject.toml>
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

IMAGE_EXTRAS: tuple[str, ...] = ()
_INSTALLED_FROM_SOURCE = {"factory-sdk"}


def image_requirements(pyproject_path: Path) -> list[str]:
    with open(pyproject_path, "rb") as pyproject:
        project = tomllib.load(pyproject)["project"]
    extras = project.get("optional-dependencies", {})
    declared = list(project["dependencies"])
    for extra in IMAGE_EXTRAS:
        declared += extras[extra]
    return [req for req in declared if _distribution_name(req) not in _INSTALLED_FROM_SOURCE]


def _distribution_name(requirement: str) -> str:
    return re.split(r"[\s\[<>=!~;]", requirement, maxsplit=1)[0].lower().replace("_", "-")


if __name__ == "__main__":
    print("\n".join(image_requirements(Path(sys.argv[1]))))
