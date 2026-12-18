"""Loading factory/.env is the worker entry point's job, not an import side
effect: importing factory.temporal_worker must leave os.environ alone, and
main() must load .env before any setting is read."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path
from unittest.mock import patch

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_importing_the_worker_does_not_load_dotenv():
    # A fresh interpreter: this session has already imported the module.
    probe = textwrap.dedent("""
        import dotenv
        calls = []
        dotenv.load_dotenv = lambda *a, **k: calls.append(a) or True
        import factory.worker_loop
        print("load_dotenv calls:", len(calls))
    """)
    completed = subprocess.run([sys.executable, "-c", probe], cwd=_REPO_ROOT,
                               capture_output=True, text=True, timeout=120)
    assert completed.returncode == 0, completed.stderr
    assert "load_dotenv calls: 0" in completed.stdout


class _StopAfterSettingsRead(Exception):
    pass


async def test_main_loads_dotenv_before_the_settings_are_read(tmp_path, monkeypatch):
    import factory.worker_loop as wl
    from factory.agent_workspace import dispatcher

    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text("FACTORY_SANDBOX_MODE=docker\n")
    monkeypatch.setattr(wl, "LOCAL_DOTENV_PATH", str(dotenv_file))
    seen: dict = {}

    def read_settings_then_stop() -> None:
        seen["sandbox_mode"] = dispatcher._sandbox_mode()
        raise _StopAfterSettingsRead

    monkeypatch.setattr(wl, "_configure_backend", read_settings_then_stop)
    with patch.dict(os.environ, clear=False):
        os.environ.pop("FACTORY_SANDBOX_MODE", None)
        with pytest.raises(_StopAfterSettingsRead):
            await wl.main()

    assert seen == {"sandbox_mode": "docker"}
