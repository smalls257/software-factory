"""Keeping a failed run's Codespace for a person to take over, and recognizing it again later.

A kept Codespace is renamed `kept-until-<expiry>-<run8>`: the name alone tells the sweep when to
delete it, so the sweep needs no orchestrator lookup and no registry entry for the run.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from factory.agent_workspace._codespaces_ready import CONTROL_TIMEOUT_SECONDS
from factory.agent_workspace._codespaces_scrub import scrub_steps
from factory.agent_workspace._codespaces_ssh import _gh, exec_in_sandbox
from factory.agent_workspace.kept_sandbox import KeptSandbox
from factory.result import Err, Ok, Result

logger = logging.getLogger(__name__)

KEEP_HOURS = 24
RETENTION_PERIOD = f"{KEEP_HOURS}h"
_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
# Anything that merely starts with "kept-until-" but fails this is not ours and is never touched.
_MARKER = re.compile(r"^kept-until-(\d{8}T\d{6}Z)-([0-9a-f]{8})$")


def kept_display_name(run_id: str, expires_at: datetime) -> str:
    return f"kept-until-{expires_at.astimezone(timezone.utc).strftime(_STAMP_FORMAT)}-{run_id[:8]}"


def kept_until(display_name: str) -> datetime | None:
    match = _MARKER.match(display_name)
    if not match:
        return None
    return datetime.strptime(match.group(1), _STAMP_FORMAT).replace(tzinfo=timezone.utc)


def expired_kept(codespaces: list[dict[str, str]], now: datetime) -> list[dict[str, str]]:
    return [c for c in codespaces if (expiry := kept_until(c["displayName"])) is not None and expiry <= now]


def keep_sandbox(sandbox_id: str, run_id: str, now: datetime | None = None) -> Result[KeptSandbox]:
    """Scrub factory credentials, then mark the Codespace kept; Err says which step failed."""
    # UTC, whole seconds: the orchestrator rebuilds this name from the stored expiry and refuses to delete on any difference.
    expires_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0) + timedelta(hours=KEEP_HOURS)
    name = kept_display_name(run_id, expires_at)
    if kept_until(name) is None:
        return _failed(run_id, f"run id {run_id!r} cannot form a kept-sandbox marker ({name!r})")
    scrubbed = _scrub(sandbox_id, run_id)
    return scrubbed if isinstance(scrubbed, Err) else _rename(sandbox_id, run_id, name, expires_at)


def _scrub(sandbox_id: str, run_id: str) -> Err | None:
    for label, argv in scrub_steps():
        done = exec_in_sandbox(sandbox_id, argv, cwd="/", timeout=CONTROL_TIMEOUT_SECONDS)
        if done.returncode != 0:
            return _failed(run_id, f"could not {label} in {sandbox_id}: {done.stderr.strip()}")
        logger.info("kept sandbox %s: %s: %s", sandbox_id, label, (done.stdout or "").strip() or "done", extra={"run_id": run_id})
    return None


def _rename(sandbox_id: str, run_id: str, name: str, expires_at: datetime) -> Result[KeptSandbox]:
    edit = _gh(["codespace", "edit", "-c", sandbox_id, "--display-name", name], timeout=CONTROL_TIMEOUT_SECONDS)
    if edit.returncode != 0:
        return _failed(run_id, f"gh codespace edit failed for {sandbox_id}: {edit.stderr.strip()}")
    return Ok(KeptSandbox(name=sandbox_id, expires_at=expires_at))


def _failed(run_id: str, reason: str) -> Err:
    logger.error("sandbox was not kept: %s", reason, extra={"run_id": run_id})
    return Err(reason)
