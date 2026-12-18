"""Which sandbox mode a cycle runs in, its egress allow-list, and the env var that carries it.

Prevents a Distributed Monolith: the worker process env is shared by concurrent runs, so
each run remembers the value it replaced and puts it back on teardown.
"""

from __future__ import annotations

import logging
import os

from factory.cycle_errors import NonRetryableCycleError
from factory.cycle_input import LoopCycleInput
from factory.cycle_provider_env import resolve_egress_allowlist

logger = logging.getLogger(__name__)
_PREV_SANDBOX_MODES: dict[str, str | None] = {}

# Worker-side, operator-owned. A run request or loop closure is attacker-influenced (issue text,
# synced definitions), so it must not be able to opt itself into the mode that has no perimeter.
ALLOW_LOCAL_SANDBOX_ENV = "FACTORY_ALLOW_LOCAL_SANDBOX"


def _resolve_sandbox_mode(inp: LoopCycleInput) -> str | None:
    raw = getattr(inp, "SandboxMode", None) or getattr(inp, "sandbox_mode", None) or (inp.Closure or {}).get("sandbox_mode")
    mode = str(raw).strip().lower() if isinstance(raw, str) and raw.strip() else None
    if mode == "local":
        _require_local_sandbox_allowed()
    return mode


def _require_local_sandbox_allowed() -> None:
    if os.environ.get(ALLOW_LOCAL_SANDBOX_ENV) == "1":
        return
    raise NonRetryableCycleError(
        "this run asks for the local sandbox, which runs the agent inside the worker with the worker's "
        f"environment and no egress control. Set {ALLOW_LOCAL_SANDBOX_ENV}=1 on the worker to allow it; "
        "a run request cannot enable it for itself."
    )


def sandbox_egress_allowlist(mode: str, provider_env: dict[str, str], closure: dict | None) -> list[str] | None:
    """Docker enforces the allow-list and Codespaces applies its own opt-in guard to it.
    Local cannot enforce one and refuses it; a run submitted as local is the operator's
    choice to go without egress control, so it gets none and the log says so."""
    if mode == "local":
        logger.warning("sandbox mode local: egress is unrestricted (only docker enforces an allow-list)")
        return None
    return resolve_egress_allowlist(provider_env, closure)


def remember_and_set_sandbox_mode(run_id: str, mode: str) -> None:
    _PREV_SANDBOX_MODES[run_id] = os.environ.get("FACTORY_SANDBOX_MODE")
    os.environ["FACTORY_SANDBOX_MODE"] = mode


def restore_sandbox_mode(run_id: str) -> None:
    if run_id not in _PREV_SANDBOX_MODES:
        return
    previous = _PREV_SANDBOX_MODES.pop(run_id)
    if previous is None:
        os.environ.pop("FACTORY_SANDBOX_MODE", None)
    else:
        os.environ["FACTORY_SANDBOX_MODE"] = previous
