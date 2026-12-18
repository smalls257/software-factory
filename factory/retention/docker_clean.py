"""Prune dangling Docker images (with age filter) and unused volumes.

Docker's `volume prune` does not support `--filter until=`; we only apply the
age filter to images. Volumes are pruned whenever they become unused."""
from __future__ import annotations

import logging
import subprocess

logger = logging.getLogger(__name__)


def prune_docker(days: int) -> None:
    _prune_images_older_than(days)
    _prune_unused_volumes()


def _prune_images_older_than(days: int) -> None:
    hours = days * 24
    cmd = ["docker", "image", "prune", "-f", "--filter", f"until={hours}h"]
    _run_and_log("image", cmd)


def _prune_unused_volumes() -> None:
    _run_and_log("volume", ["docker", "volume", "prune", "-f"])


def _run_and_log(target: str, cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    logger.info("retention.docker: %s prune rc=%d stdout=%s",
                target, result.returncode, (result.stdout or "").strip())
