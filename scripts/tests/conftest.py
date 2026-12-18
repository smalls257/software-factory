"""Fixtures shared by the planted-violation test modules."""
import shutil

import pytest


@pytest.fixture(scope="module")
def semgrep_available() -> None:
    if shutil.which("semgrep") is None:
        pytest.skip("semgrep not installed")
