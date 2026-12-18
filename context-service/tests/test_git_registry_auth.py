"""How a git artifact source authenticates: the registry token, github.com only, and loud refusals.

Split from test_git_registry.py, which was over the module-size cap.
"""
import pytest
from fastapi.testclient import TestClient

from src.models.artifact_models import ArtifactSource
from tests.test_git_registry import _make_app


def _source(url="https://github.com/org/repo.git", mode="github_read") -> ArtifactSource:
    return ArtifactSource(name="priv", kind="git_repo", repo_url=url, auth_mode=mode)


@pytest.mark.asyncio
async def test_github_read_missing_token_fails_loud_naming_the_variable(monkeypatch):
    from src.git_sync import GitSyncError, _resolve_token

    monkeypatch.delenv("REGISTRY_GITHUB_TOKEN", raising=False)
    with pytest.raises(GitSyncError) as raised:
        await _resolve_token(_source())
    assert raised.value.status_code == 422 and "REGISTRY_GITHUB_TOKEN" in str(raised.value)


@pytest.mark.asyncio
async def test_github_read_uses_the_registry_token_and_never_asks_the_orchestrator(monkeypatch):
    from src.git_sync import _resolve_token

    monkeypatch.setenv("REGISTRY_GITHUB_TOKEN", "registry-read-only")
    monkeypatch.setenv("GITHUB_TOKEN", "ambient-not-used")
    monkeypatch.setenv("ORCHESTRATOR_URL", "http://127.0.0.1:9")  # unreachable: any call would error
    assert await _resolve_token(_source()) == "registry-read-only"


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["https://evil.example/repo.git", "https://github.com.evil.example/r.git", "http://github.com/o/r.git", "git@github.com:o/r.git"])
async def test_github_read_is_refused_for_a_host_that_is_not_github_com(monkeypatch, url):
    from src.git_sync import GitSyncError, _resolve_token

    monkeypatch.setenv("REGISTRY_GITHUB_TOKEN", "registry-read-only")
    with pytest.raises(GitSyncError) as raised:
        await _resolve_token(_source(url))
    assert raised.value.status_code == 422 and "registry-read-only" not in str(raised.value)


@pytest.mark.asyncio
async def test_unauthenticated_sources_need_no_token(monkeypatch):
    from src.git_sync import _resolve_token

    monkeypatch.delenv("REGISTRY_GITHUB_TOKEN", raising=False)
    assert await _resolve_token(_source(mode="none")) is None


def test_secret_ref_auth_mode_is_refused_with_422():
    client = TestClient(_make_app())
    res = client.post("/api/sources", json={"name": "s", "repo_url": "https://github.com/o/r.git", "auth_mode": "secret_ref"})
    assert res.status_code == 422


def test_a_free_form_env_var_name_is_refused_with_422():
    client = TestClient(_make_app())
    res = client.post("/api/sources", json={"name": "s", "repo_url": "https://github.com/o/r.git", "auth_secret_ref": "ANY_ENV"})
    assert res.status_code == 422 and "auth_secret_ref is removed" in res.text


def test_a_failed_sync_for_missing_token_is_recorded_as_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_REGISTRY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("REGISTRY_GITHUB_TOKEN", raising=False)
    client = TestClient(_make_app())
    client.post("/api/sources", json={"name": "gh", "repo_url": "https://github.com/o/r.git", "auth_mode": "github_read"})
    assert client.post("/api/sources/gh/sync").status_code == 422
    assert client.get("/api/sources/gh").json()["last_sync_status"] == "error"
