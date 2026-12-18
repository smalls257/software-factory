"""Who the factory says it is on GitHub, and who it is: App bots in App mode, the token's user in PAT mode."""
from __future__ import annotations

import httpx
import pytest

from factory import github_identity as identity


@pytest.fixture(autouse=True)
def fresh_cache():
    identity.token_login.cache_clear()


def _github_answers(monkeypatch, status: int, body: dict):
    seen = []

    def get(url, **kwargs):
        seen.append((url, kwargs["headers"]["Authorization"]))
        return httpx.Response(status, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(identity.httpx, "get", get)
    return seen


def test_the_token_login_is_the_user_github_reports(monkeypatch):
    seen = _github_answers(monkeypatch, 200, {"login": "octo-dev"})

    assert identity.token_login("ghp_x") == "octo-dev"
    assert seen == [("https://api.github.com/user", "Bearer ghp_x")]


def test_the_token_user_is_looked_up_once_per_token(monkeypatch):
    seen = _github_answers(monkeypatch, 200, {"login": "octo-dev"})

    identity.token_login("ghp_x"), identity.token_login("ghp_x")

    assert len(seen) == 1


def test_an_invalid_token_fails_loudly(monkeypatch):
    _github_answers(monkeypatch, 401, {"message": "Bad credentials"})

    with pytest.raises(RuntimeError, match="401.*GITHUB_TOKEN"):
        identity.token_login("ghp_bad")


def test_in_app_mode_the_signature_links_the_reviewer_app(monkeypatch):
    monkeypatch.setattr(identity, "active_auth_mode", lambda: "app")

    assert identity.signature("reviewer", "ghs_x") == (
        "> 🤖 [software-factory-reviewer[bot]](https://github.com/apps/software-factory-reviewer)"
    )


def test_in_pat_mode_the_signature_names_the_token_user_and_links_no_app(monkeypatch):
    monkeypatch.setattr(identity, "active_auth_mode", lambda: "pat")
    _github_answers(monkeypatch, 200, {"login": "octo-dev"})

    text = identity.signature("reviewer", "ghp_x")

    assert "octo-dev" in text and "personal access token" in text
    assert "github.com/apps" not in text and "[bot]" not in text


def test_the_commit_author_never_claims_an_app_bot():
    assert "[bot]" not in " ".join(identity.commit_identity_args())
    assert identity.commit_identity_args()[1].startswith("user.name=")
