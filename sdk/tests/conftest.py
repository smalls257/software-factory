from pathlib import Path

import pytest

import factory_sdk.cli as cli

_REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _isolated_cli_environment(monkeypatch):
    """A developer's exported credentials must not decide whether these tests
    pass; the transports are module globals, so each test also starts clean.
    """
    monkeypatch.delenv("CONTEXT_SERVICE_API_KEY", raising=False)
    monkeypatch.setenv("ORCHESTRATOR_API_KEY", "test-key")
    yield
    cli._publish_transport = None
    cli._run_transport = None


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A real directory shaped like a clone: the repo's own templates, nothing else."""
    root = tmp_path / "clone"
    (root / "factory").mkdir(parents=True)
    for name in (".env.example", "docker-compose.yml", "factory/.env.example"):
        (root / name).write_text((_REPO_ROOT / name).read_text())
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.chdir(root)
    return root
