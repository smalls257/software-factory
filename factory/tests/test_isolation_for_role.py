"""Contract tests for isolation.isolation_for_role.

These tests lock in two negentropic properties:

1. A role that declares unix_user MUST get unix_user isolation when that
   user exists — never the global fallback. A previous version silently
   fell back to FACTORY_ISOLATION when the named user was missing, which
   masked image-misconfiguration as a passing test run.
2. A role that declares a unix_user the host does not have MUST raise.
   Silent fallback there is worse than a crash: it lets agent code run
   with the worker's privileges instead of the per-role sandbox identity.
"""

from __future__ import annotations

import subprocess
from unittest.mock import patch

import pytest

from factory.isolation import isolation_for_role
from factory.isolation.none import NoIsolation
from factory.isolation.unix_user import UnixUserIsolation


def _id_returncode(user: str) -> int:
    return subprocess.run(["id", user], capture_output=True).returncode


def test_role_with_existing_unix_user_returns_unix_user_isolation():
    # Use 'root' — guaranteed to exist on every POSIX host and in containers.
    cfg = {"unix_user": "root"}
    iso = isolation_for_role(cfg)
    assert isinstance(iso, UnixUserIsolation)
    assert iso._user == "root"


def test_role_with_missing_unix_user_raises_not_falls_back():
    cfg = {"unix_user": "definitely-not-a-real-user-xyz"}
    with pytest.raises(RuntimeError, match="does not exist"):
        isolation_for_role(cfg)


def test_role_without_unix_user_uses_global_default():
    # When the global mode is 'none' the role must inherit it.
    with patch("factory.isolation._MODE", "none"):
        iso = isolation_for_role({})
        assert isinstance(iso, NoIsolation)


def test_explicit_env_none_overrides_role_unix_user():
    """FACTORY_ISOLATION=none in the run's env is an explicit opt-out and must
    win over a role's unix_user — not get silently overridden by it. This is
    the fake-model test path: role_runner builds an env with FACTORY_ISOLATION
    =none, but coder.yaml/test_writer.yaml/reviewer.yaml declare unix_user, so
    without this precedence the tests get real unix_user isolation they asked
    not to have (task #28, Defect A)."""
    cfg = {"unix_user": "root"}
    iso = isolation_for_role(cfg, env={"FACTORY_ISOLATION": "none"})
    assert isinstance(iso, NoIsolation)


def test_explicit_env_none_overrides_even_a_nonexistent_unix_user():
    """The opt-out must win before the unix_user existence check even runs —
    otherwise a role naming a user missing from a FACTORY_ISOLATION=none host
    (e.g. a laptop with no agent-* users at all) raises instead of honouring
    the opt-out."""
    cfg = {"unix_user": "definitely-not-a-real-user-xyz"}
    iso = isolation_for_role(cfg, env={"FACTORY_ISOLATION": "none"})
    assert isinstance(iso, NoIsolation)


def test_role_unix_user_still_wins_over_default_when_not_explicitly_none():
    """Precedence is narrowly scoped: only an explicit 'none' overrides the
    role. An env without that key (or a different value) must not weaken the
    existing role_cfg > global-default precedence."""
    cfg = {"unix_user": "root"}
    iso = isolation_for_role(cfg, env={"SOME_OTHER_VAR": "x"})
    assert isinstance(iso, UnixUserIsolation)
    assert iso._user == "root"
