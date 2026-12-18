"""What a freshly created Codespace tells us about itself: when it accepts ssh, and where its home is.

Split from codespaces.py so that adapter stays the lifecycle owner; everything here is learned by
asking the Codespace rather than assumed from the default devcontainer image.
"""

from __future__ import annotations

import dataclasses, logging, time

from factory.agent_workspace._codespaces_ssh import exec_in_sandbox
from factory.engines.types import EngineToolchain

logger = logging.getLogger(__name__)

CONTROL_TIMEOUT_SECONDS = 120
READY_ATTEMPTS = 6
READY_BACKOFF_SECONDS = 5
SSH_SERVER_MISSING_MARKER = "failed to start SSH server"
SSHD_FEATURE = "ghcr.io/devcontainers/features/sshd:1"

# `version` is "unprobed" because no Codespace exists at declaration time. The home is only the
# default image's guess: devcontainer images differ (`node` on typescript-node), so `resolve_toolchains`
# replaces it with the Codespace's real $HOME before any consumer stages a file under it.
_DECLARED_CLI_TOOLCHAIN = EngineToolchain(
    version="unprobed", home="/home/codespace", artifact_root="/home/codespace/.factory-artifacts",
)


def resolve_toolchains(sandbox_id: str, declared: dict[str, EngineToolchain]) -> dict[str, EngineToolchain]:
    """Re-root each declared toolchain at the Codespace's real $HOME; an unusable answer raises."""
    home = _probe_home(sandbox_id)
    return {
        engine: dataclasses.replace(toolchain, home=home, artifact_root=f"{home}/.factory-artifacts")
        for engine, toolchain in declared.items()
    }


def _probe_home(sandbox_id: str) -> str:
    probe = exec_in_sandbox(sandbox_id, ["bash", "-c", 'printf %s "$HOME"'], cwd="/", timeout=CONTROL_TIMEOUT_SECONDS)
    home = probe.stdout.strip()
    if probe.returncode != 0 or not home.startswith("/"):
        raise RuntimeError(
            f"could not resolve $HOME in Codespace {sandbox_id} (exit {probe.returncode}, "
            f"stdout {probe.stdout.strip()!r}, stderr {probe.stderr.strip()!r}); "
            "engine files cannot be staged without an absolute home"
        )
    return home


def await_ready(name: str) -> None:
    probe = None
    for attempt in range(READY_ATTEMPTS):
        probe = exec_in_sandbox(name, ["true"], cwd="/", timeout=CONTROL_TIMEOUT_SECONDS)
        if probe.returncode == 0:
            return
        _refuse_missing_ssh_server(name, probe.stderr)
        logger.info("Codespace %s not ready (attempt %d/%d): %s",
                    name, attempt + 1, READY_ATTEMPTS, probe.stderr.strip())
        time.sleep(READY_BACKOFF_SECONDS)
    raise RuntimeError(
        f"Codespace {name} never accepted an ssh command in {READY_ATTEMPTS} attempts; "
        f"last stderr: {probe.stderr.strip()!r}"
    )


def _refuse_missing_ssh_server(name: str, stderr: str) -> None:
    # A Codespace still provisioning fails differently and recovers; this one never does, so waiting only hides it.
    if SSH_SERVER_MISSING_MARKER in stderr:
        raise RuntimeError(
            f"Codespace {name} has no SSH server, so the factory cannot run commands in it "
            f"({stderr.strip()!r}). Add the devcontainer feature `{SSHD_FEATURE}` to the repo's devcontainer.json."
        )
