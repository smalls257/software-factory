"""Doctor probes for the host paths `factory dev` mounts into the stack.

Prevents a Black Box at first boot: a missing or wrong HOST_* path fails here with the
fix, instead of surfacing later as a container that starts with an empty mount.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from factory_sdk.probe_result import ProbeResult, ProbeStatus



def probe_factory_dir(
    env: Mapping[str, str],
    exists: Callable[[str], bool] = lambda p: Path(p).is_dir(),
) -> ProbeResult:
    """Pass when HOST_FACTORY_DIR is set and points at an existing directory."""
    val = env.get("HOST_FACTORY_DIR", "")
    if not val:
        return ProbeResult(
            name="HOST_FACTORY_DIR",
            status=ProbeStatus.FAIL,
            detail="HOST_FACTORY_DIR is not set",
            remediation="Set HOST_FACTORY_DIR in .env to the absolute path of "
                        "the `factory/` checkout. See .env.example.",
        )
    if not exists(val):
        return ProbeResult(
            name="HOST_FACTORY_DIR",
            status=ProbeStatus.FAIL,
            detail=f"HOST_FACTORY_DIR points at {val} which does not exist",
            remediation="Edit .env so HOST_FACTORY_DIR points at the real "
                        "`factory/` directory.",
        )
    return ProbeResult(
        name="HOST_FACTORY_DIR",
        status=ProbeStatus.PASS,
        detail=f"HOST_FACTORY_DIR={val}",
        remediation="",
    )


def probe_host_python(
    env: Mapping[str, str],
    exists: Callable[[str], bool] = lambda p: Path(p).is_file(),
) -> ProbeResult:
    """Pass when HOST_PYTHON_EXECUTABLE points at an existing file."""
    val = env.get("HOST_PYTHON_EXECUTABLE", "")
    if not val:
        return ProbeResult(
            name="HOST_PYTHON_EXECUTABLE",
            status=ProbeStatus.FAIL,
            detail="HOST_PYTHON_EXECUTABLE is not set",
            remediation="Set HOST_PYTHON_EXECUTABLE in .env to the venv python path.",
        )
    if not exists(val):
        return ProbeResult(
            name="HOST_PYTHON_EXECUTABLE",
            status=ProbeStatus.FAIL,
            detail=f"HOST_PYTHON_EXECUTABLE={val} does not exist",
            remediation="Run `python -m venv .venv && .venv/bin/pip install -e ./sdk` "
                        "and update HOST_PYTHON_EXECUTABLE to the resulting path.",
        )
    return ProbeResult(
        name="HOST_PYTHON_EXECUTABLE",
        status=ProbeStatus.PASS,
        detail=f"HOST_PYTHON_EXECUTABLE={val}",
        remediation="",
    )
