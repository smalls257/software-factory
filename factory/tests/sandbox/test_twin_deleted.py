"""PH2 Task 8: the never-executed hardened twin must be gone, and no stale
runner-image reference may survive in source.
"""
import importlib
import pathlib
import subprocess

import pytest

# The factory package root (…/software-factory/factory), resolved from this
# file so the guard is independent of pytest's cwd. A relative "factory/" path
# resolved to a non-existent dir when run from inside factory/, making the guard
# pass vacuously — hence the absolute anchor.
_FACTORY_DIR = pathlib.Path(__file__).resolve().parents[2]
_THIS_FILE = pathlib.Path(__file__).name

# The banned literal is assembled at runtime so this test file does not itself
# contain it (a grep for the literal would otherwise always self-match). Combined
# with --exclude of this file, the guard validates the real property, not itself.
_BANNED_RUNNER_IMAGE = "factory-runner" + ":dev"


def test_runtime_twin_is_deleted():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("factory.sandbox.runtime")


def test_no_runner_dev_image_reference():
    # Scan ALL file types (not just *.py): the twin image could be reintroduced in
    # a Dockerfile / docker-compose.yml / shell script — infra is exactly where it
    # would come back. -I skips binaries; --exclude-dir drops caches and vendored
    # trees; --exclude drops this guard file so the assembled literal cannot self-match.
    out = subprocess.run(
        ["grep", "-rnI",
         "--exclude-dir=__pycache__", "--exclude-dir=.venv", "--exclude-dir=node_modules",
         f"--exclude={_THIS_FILE}",
         _BANNED_RUNNER_IMAGE, str(_FACTORY_DIR)],
        capture_output=True, text=True).stdout
    assert out.strip() == "", f"stale runner:dev refs: {out}"
