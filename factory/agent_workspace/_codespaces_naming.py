"""How a run's Codespace is named and which repository it is cut from; pure, no `gh` calls."""

from __future__ import annotations

import re

# The orphan sweep finds a run's Codespace by this tag, so a name that cannot carry it is refused up front.
DISPLAY_PREFIX = "factory-run-"
DISPLAY_NAME_LIMIT = 48
_REPO_URL = re.compile(r"^(?:https?://(?:[^/@]+@)?[^/]+/|git@[^:]+:)(?P<slug>[^/]+/[^/]+?)(?:\.git)?/?$")


def repo_slug(repo_url: str) -> str:
    match = _REPO_URL.match(repo_url.strip())
    if not match:
        raise ValueError(f"cannot derive owner/repo from {repo_url!r} for a Codespace")
    return match.group("slug")


def display_name(run_id: str) -> str:
    name = f"{DISPLAY_PREFIX}{run_id}"
    if len(name) > DISPLAY_NAME_LIMIT:
        raise ValueError(f"run_id {run_id!r} is too long to tag a Codespace ({len(name)} > {DISPLAY_NAME_LIMIT})")
    return name
