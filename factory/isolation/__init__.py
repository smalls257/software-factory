"""Isolation strategy — controls which OS user runs agent commands.

Configure via FACTORY_ISOLATION env var:
  unix_user  (default) — commands run as FACTORY_AGENT_USER via sudo
  none       — commands run as the current process user (dev/CI escape hatch)

Individual roles can override this with a 'unix_user' field in their role
config (roles/<role>.yaml). Use isolation_for_role(role_cfg) at call sites
that have a role config available.

Preconditions for unix_user isolation are baked into the worker image
(factory/docker/Dockerfile.worker) — agent-* OS users and sudoers rules
are created at build time. If a role specifies a unix_user that does not
exist on this host, this module raises rather than falls back: a silent
fallback would mask misconfiguration and let agent code run with the
worker's privileges. Loud failure forces the operator to fix the image.
"""

from __future__ import annotations

import logging
import os
import subprocess

from factory.isolation.none import NoIsolation
from factory.isolation.unix_user import UnixUserIsolation

logger = logging.getLogger(__name__)

IsolationStrategy = NoIsolation | UnixUserIsolation

_MODE = os.environ.get("FACTORY_ISOLATION", "unix_user")


def get_isolation() -> IsolationStrategy:
    """Return the process-wide isolation strategy from FACTORY_ISOLATION env var."""
    if _MODE == "unix_user":
        return UnixUserIsolation()
    if _MODE == "none":
        return NoIsolation()
    raise ValueError(f"Unknown FACTORY_ISOLATION={_MODE!r}. Valid values: none, unix_user")


def isolation_for_role(role_cfg: dict, env: dict | None = None) -> IsolationStrategy:
    """Return the isolation strategy for a role.

    Precedence:
      1. env["FACTORY_ISOLATION"] == "none" — explicit opt-out for THIS run.
         Wins over role_cfg unconditionally: a caller that built an env
         specifically to disable isolation (e.g. the fake-model test path)
         means it, even for a role that names a unix_user. `env` defaults to
         the live process environment — checked fresh on every call, not the
         `_MODE` constant captured once at import.
      2. role_cfg["unix_user"] — explicit per-role user (e.g. agent-coder)
      3. FACTORY_ISOLATION env var — global default

    If the role names a unix_user that does not exist on this host, raises
    RuntimeError. We refuse to silently fall back: the worker image is
    expected to create every agent user at build time (Dockerfile.worker),
    and a missing user means the image is broken, not the runtime. This
    check is skipped entirely when the explicit opt-out above already fired
    — a host with FACTORY_ISOLATION=none has no obligation to have agent-*
    users provisioned at all.
    """
    source = os.environ if env is None else env
    if source.get("FACTORY_ISOLATION") == "none":
        return NoIsolation()
    unix_user = role_cfg.get("unix_user")
    if not unix_user:
        return get_isolation()
    if subprocess.run(["id", unix_user], capture_output=True).returncode != 0:
        raise RuntimeError(
            f"Role specifies unix_user={unix_user!r} but that OS user does not "
            f"exist on this host. Rebuild the worker image (Dockerfile.worker "
            f"creates agent-* users) or fix the role config."
        )
    return UnixUserIsolation(user=unix_user)
