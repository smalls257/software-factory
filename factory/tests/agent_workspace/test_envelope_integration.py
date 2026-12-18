"""Docker-backed envelope checks. Skips where docker is unavailable.

Full e2e (a real coder run blocked from context-service during a live pipeline)
needs the running stack; see the PH2 plan. These assert the container-level
envelope controls land, using the same flags the compose service sets.
"""
import shutil, subprocess, json
import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("docker") is None, reason="docker required"),
]


def _inspect(cid, fmt):
    return subprocess.run(["docker", "inspect", "-f", fmt, cid],
                          capture_output=True, text=True).stdout.strip()


def test_hardened_container_has_envelope_and_no_shared_net():
    # Launch a plain container with the same flags the compose service sets.
    cid = subprocess.run(
        ["docker", "run", "-d", "--rm",
         "--network", "none",
         "--cap-drop=ALL", "--security-opt=no-new-privileges",
         "--read-only", "--pids-limit", "256", "--tmpfs", "/tmp:size=512m",
         "alpine:3.20", "sleep", "60"],
        capture_output=True, text=True, check=True).stdout.strip()
    try:
        assert "ALL" in _inspect(cid, "{{.HostConfig.CapDrop}}")
        assert _inspect(cid, "{{.HostConfig.ReadonlyRootfs}}") == "true"
        assert _inspect(cid, "{{.HostConfig.PidsLimit}}") == "256"
        assert "no-new-privileges" in _inspect(cid, "{{.HostConfig.SecurityOpt}}")
        nets = json.loads(_inspect(cid, "{{json .NetworkSettings.Networks}}"))
        assert "software-factory_default" not in nets
        # read-only rootfs: /tmp (tmpfs) writable, / not.
        assert subprocess.run(["docker", "exec", cid, "touch", "/tmp/ok"]).returncode == 0
        assert subprocess.run(["docker", "exec", cid, "touch", "/nope"]).returncode != 0
    finally:
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True)
