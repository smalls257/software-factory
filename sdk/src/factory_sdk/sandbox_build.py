"""Build the sandbox images a Docker-mode run needs.

They sit under the compose `build` profile, so `docker compose up` never builds
them and every run fails at sandbox creation on a fresh machine.
"""
from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Mapping
from typing import Any

from factory_sdk.compose_images import ComposeUnreadable, build_profile_images, compose_file_from
from factory_sdk.setup_probes import DockerUnavailable, build_command, missing_sandbox_images


def build_missing_sandbox_images(env: Mapping[str, str], run_cmd: Callable[..., Any] = subprocess.run) -> int | None:
    """Build whatever is absent; return 1 on failure, else None. Output streams to the terminal."""
    try:
        wanted = build_profile_images(compose_file_from(env))
        missing = missing_sandbox_images(wanted, run_cmd)
    except (ComposeUnreadable, DockerUnavailable) as exc:
        sys.stderr.write(f"Cannot check sandbox images: {exc}\n")
        return 1
    if not missing:
        return None
    services = [wanted[image] for image in missing]
    sys.stdout.write(f"Building sandbox images (first run takes several minutes): {', '.join(missing)} ...\n")
    proc = run_cmd(["docker", "compose", "--profile", "build", "build", *services])
    if proc.returncode != 0:
        sys.stderr.write(f"Sandbox image build failed (docker compose exited {proc.returncode}); "
                         f"re-run: {build_command(services)}\n")
        return 1
    return None
