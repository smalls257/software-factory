"""Root conftest — runs before any test module is imported.

factory/secrets/ shadows the stdlib `secrets` module because pytest adds the
parent of the `factory` package directory to sys.path. This conftest pre-loads
the real stdlib `secrets` into sys.modules so that libraries like starlette
(which need `secrets.token_hex`) can import it correctly.

Without this, importing fastapi.testclient raises:
    ImportError: cannot import name 'token_hex' from 'secrets'
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sysconfig
import sys
from pathlib import Path

import pytest


def _preload_stdlib_secrets() -> None:
    secrets_path = os.path.join(sysconfig.get_path("stdlib"), "secrets.py")
    if not os.path.exists(secrets_path):
        return
    spec = importlib.util.spec_from_file_location("secrets", secrets_path)
    if spec is None or spec.loader is None:
        return
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    sys.modules["secrets"] = module


_preload_stdlib_secrets()


def _pin_langfuse_credentials_empty() -> None:
    # Defence in depth: any load of factory/.env (the worker's main(), or a
    # future import-time load_dotenv) copies its real Langfuse credentials
    # into os.environ, and get_client() then arms a live exporter whose
    # exit-time flush to the absent dev server prints a connection-refused
    # traceback. load_dotenv never overrides an existing key, so pinning them
    # empty here keeps tracing off for the whole session. Tests that need a
    # client set the keys with monkeypatch.setenv.
    for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        os.environ[key] = ""


_pin_langfuse_credentials_empty()


# ─── Isolation setup ──────────────────────────────────────────────────────────
#
# Production default is FACTORY_ISOLATION=unix_user (see factory/isolation/__init__.py)
# and the worker image bakes in agent-* users at build time. Tests on a dev
# host still need to exercise that code path, so we attempt to create the
# users at session start via passwordless sudo. If the host can't create
# them (no passwordless sudo) we fall back to FACTORY_ISOLATION=none for the
# bulk of the suite — but the dedicated isolation tests refuse to silently
# skip; they fail loudly so coverage gaps stay visible.

_AGENT_USERS = [
    "agent-factory",
    "agent-coder",
    "agent-reviewer",
    "agent-test-writer",
    "agent-intake",
]
_SETUP_SCRIPT = Path(__file__).parent / "scripts" / "setup_unix_users.sh"


def _missing_agent_users() -> list[str]:
    return [
        u for u in _AGENT_USERS
        if subprocess.run(["id", u], capture_output=True).returncode != 0
    ]


def _try_create_agent_users() -> tuple[bool, str]:
    """Run setup_unix_users.sh via passwordless sudo. Returns (ok, message)."""
    if not _SETUP_SCRIPT.exists():
        return False, f"setup script not found at {_SETUP_SCRIPT}"
    result = subprocess.run(
        ["sudo", "-n", "bash", str(_SETUP_SCRIPT)],
        capture_output=True, text=True,
    )
    return result.returncode == 0, (result.stderr or result.stdout).strip()


_initial_missing = _missing_agent_users()
if _initial_missing:
    _ok, _msg = _try_create_agent_users()
    if not _ok:
        # Cannot create users non-interactively. Fall back to FACTORY_ISOLATION=none
        # so existing tests still run; dedicated isolation tests will fail with a
        # clear instruction (better than a silent skip — see test_unix_user_isolation.py).
        sys.stderr.write(
            f"[factory tests] agent-* users missing ({_initial_missing}); "
            f"passwordless sudo unavailable: {_msg}\n"
            f"[factory tests] Falling back to FACTORY_ISOLATION=none for non-isolation tests.\n"
            f"[factory tests] To exercise unix_user isolation, run:\n"
            f"  sudo bash {_SETUP_SCRIPT}\n"
        )
        os.environ["FACTORY_ISOLATION"] = "none"


def pytest_configure(config: pytest.Config) -> None:
    """Make pytest tmp dirs traversable by agent-* users when isolation is on.

    macOS user-private temp folders (/private/var/folders/.../T/) are mode 0700
    and cannot be entered by agent-* users (different uid), so any test that
    drives a subprocess under unix_user isolation against tmp_path fails with
    "Permission denied" before the test body even starts. Even relocating
    basetemp under /tmp is not enough — pytest's TempPathFactory.mktemp
    deliberately creates each directory with mode 0700. We patch mktemp to
    chmod the freshly-created dir (and the basetemp parents) to 0755 so the
    agent uid can traverse in. Real user-private dirs elsewhere on the host
    are untouched.

    Only applied when isolation actually fell through to unix_user — if
    FACTORY_ISOLATION=none the default pytest tmp is fine.
    """
    if os.environ.get("FACTORY_ISOLATION") == "none":
        return
    if not config.option.basetemp:
        base = Path("/tmp/factory-tests")
        # Stale dirs from a previous run may contain agent-owned files (e.g.
        # .pi/agent/, created via sudo) that the current user cannot rm.
        # Reclaim ownership via sudo chown (passwordless per setup_unix_users.sh)
        # before pytest's own cleanup pass runs, so it doesn't ERROR out trying
        # to remove files it lacks permission on.
        if base.exists():
            subprocess.run(
                ["sudo", "-n", "chown", "-R", f"{os.getuid()}:{os.getgid()}", str(base)],
                capture_output=True,
            )
            shutil.rmtree(base, ignore_errors=True)
        base.mkdir(exist_ok=True)
        config.option.basetemp = str(base)

    import _pytest.tmpdir
    _orig_mktemp = _pytest.tmpdir.TempPathFactory.mktemp

    def _open_mktemp(self, basename: str, numbered: bool = True) -> Path:
        p = _orig_mktemp(self, basename, numbered)
        cur = p
        while True:
            try:
                os.chmod(cur, 0o755)
            except OSError:
                pass
            if str(cur) in ("/", "/tmp", "/private/tmp"):
                break
            cur = cur.parent
        return p

    _pytest.tmpdir.TempPathFactory.mktemp = _open_mktemp


@pytest.fixture(scope="session")
def agent_users_available() -> None:
    """Skip a test when the agent-* OS users could not be set up for this session.

    Used by integration tests that must exercise real unix_user isolation.
    """
    missing = _missing_agent_users()
    if missing:
        pytest.skip(
            f"agent-* users missing ({missing}); run sudo bash {_SETUP_SCRIPT} "
            f"to enable unix_user isolation tests"
        )
