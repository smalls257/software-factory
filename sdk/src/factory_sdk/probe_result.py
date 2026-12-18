"""The shape every doctor probe returns. Split out so probe modules can build
results without importing `doctor`, which imports them."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ProbeStatus(Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    # A check that could not be performed yet (dependency not up) — distinct
    # from PASS (checked, healthy) so doctor's output never claims health it
    # did not verify, and distinct from FAIL so it never blocks the command
    # that is what boots the dependency in the first place.
    DEFER = "DEFER"
    # Checked and imperfect, but nothing in use depends on it; never blocks.
    WARN = "WARN"


@dataclass(frozen=True)
class ProbeResult:
    name: str
    status: ProbeStatus
    detail: str
    remediation: str  # empty when PASS; concrete next step when FAIL
