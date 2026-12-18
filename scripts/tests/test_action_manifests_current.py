import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO_ROOT), str(REPO_ROOT / "scripts")]

import gen_action_manifests  # noqa: E402
from factory.action_descriptor import ActionDescriptor  # noqa: E402
from factory.catalog_nodes._base import SecretReq  # noqa: E402


def test_manifests_match_their_modules():
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "gen_action_manifests.py"), "--check"],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_generator_rejects_an_action_that_omits_its_modules_secrets():
    action = ActionDescriptor(name="x", version=1, title="X", description="d", node_type="action", entry="run")
    with pytest.raises(gen_action_manifests.SecretsNotDeclared):
        gen_action_manifests.assert_secrets_declared(action, [SecretReq("TOKEN")])
