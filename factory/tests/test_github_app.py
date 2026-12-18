"""Named identity resolution for GitHub App tokens."""

from __future__ import annotations

from unittest.mock import patch, MagicMock

import pytest

from factory.github_app import get_installation_token, get_bot_name


def test_reviewer_identity_reads_reviewer_env_vars():
    """get_installation_token(identity='reviewer') must read REVIEWER_GITHUB_APP_* vars."""
    env = {
        "REVIEWER_GITHUB_APP_ID": "999",
        "REVIEWER_GITHUB_APP_INSTALLATION_ID": "888",
        "REVIEWER_GITHUB_APP_PRIVATE_KEY": "-----BEGIN RSA PRIVATE KEY-----\nfake\n-----END RSA PRIVATE KEY-----",
    }
    with patch.dict("os.environ", env, clear=False), \
         patch("factory.github_app.jwt.encode", return_value="fake-jwt"), \
         patch("factory.github_app.httpx.post") as mock_post:
        mock_post.return_value = MagicMock(
            status_code=201,
            json=lambda: {"token": "ghs_reviewer_token"},
            raise_for_status=lambda: None,
        )
        token = get_installation_token(identity="reviewer")

    assert token == "ghs_reviewer_token"
    call_url = mock_post.call_args[0][0]
    assert "/installations/888/" in call_url


def test_primary_identity_reads_default_env_vars():
    """get_installation_token() with no args must still read GITHUB_APP_* vars."""
    env = {
        "GITHUB_APP_ID": "111",
        "GITHUB_APP_INSTALLATION_ID": "222",
        "GITHUB_APP_PRIVATE_KEY": "-----BEGIN RSA PRIVATE KEY-----\nfake\n-----END RSA PRIVATE KEY-----",
    }
    with patch.dict("os.environ", env, clear=False), \
         patch("factory.github_app.jwt.encode", return_value="fake-jwt"), \
         patch("factory.github_app.httpx.post") as mock_post:
        mock_post.return_value = MagicMock(
            status_code=201,
            json=lambda: {"token": "ghs_primary_token"},
            raise_for_status=lambda: None,
        )
        token = get_installation_token()

    assert token == "ghs_primary_token"
    call_url = mock_post.call_args[0][0]
    assert "/installations/222/" in call_url


def test_unknown_identity_raises():
    """Unknown identity must raise RuntimeError naming the identity."""
    with pytest.raises(RuntimeError, match="Unknown GitHub App identity: 'bogus'"):
        get_installation_token(identity="bogus")


def test_missing_reviewer_app_id_raises():
    """Missing REVIEWER_GITHUB_APP_ID must raise RuntimeError naming the var."""
    env = {
        "REVIEWER_GITHUB_APP_INSTALLATION_ID": "888",
        "REVIEWER_GITHUB_APP_PRIVATE_KEY": "fake-key",
        # REVIEWER_GITHUB_APP_ID intentionally absent
    }
    with patch.dict("os.environ", env, clear=True):
        with pytest.raises(RuntimeError, match="REVIEWER_GITHUB_APP_ID"):
            get_installation_token(identity="reviewer")


def test_get_bot_name_reviewer():
    assert get_bot_name("reviewer") == "software-factory-reviewer[bot]"


def test_get_bot_name_primary():
    assert get_bot_name("primary") == "software-factory-agents[bot]"


def test_get_bot_name_default():
    assert get_bot_name() == "software-factory-agents[bot]"


def test_get_bot_name_unknown_raises():
    with pytest.raises(RuntimeError, match="Unknown GitHub App identity: 'bogus'"):
        get_bot_name("bogus")


def test_pat_mode_returns_github_token_without_app_credentials():
    env = {"GITHUB_AUTH_MODE": "pat", "GITHUB_TOKEN": "ghp_user_pat_123"}
    with patch.dict("os.environ", env, clear=True):
        assert get_installation_token() == "ghp_user_pat_123"


def test_auto_mode_falls_back_to_gh_token_when_app_credentials_absent():
    env = {"GITHUB_AUTH_MODE": "auto", "GH_TOKEN": "gho_cli_token_456"}
    with patch.dict("os.environ", env, clear=True):
        assert get_installation_token() == "gho_cli_token_456"


ORCH_ENV = {"ORCHESTRATOR_URL": "http://orchestrator:8080", "ORCHESTRATOR_API_KEY": "orch-key"}
APP_ENV = {"GITHUB_APP_ID": "1", "GITHUB_APP_INSTALLATION_ID": "2", "GITHUB_APP_PRIVATE_KEY": "pem"}


def _mint(env, **kwargs):
    with patch.dict("os.environ", env, clear=True), \
         patch("factory.github_app.jwt.encode", return_value="jwt"), \
         patch("factory.github_app.httpx.post") as mock_post:
        mock_post.return_value = MagicMock(json=lambda: {"token": "ghs_x"}, raise_for_status=lambda: None)
        get_installation_token(**kwargs)
    return mock_post


def test_app_mode_mints_locally_without_calling_orchestrator():
    mock_post = _mint({**ORCH_ENV, **APP_ENV})

    urls = [call.args[0] for call in mock_post.call_args_list]
    assert urls == ["https://api.github.com/app/installations/2/access_tokens"]


def test_pat_mode_ignores_the_orchestrator_even_when_configured():
    env = {**ORCH_ENV, "GITHUB_AUTH_MODE": "pat", "GITHUB_TOKEN": "ghp_env"}
    with patch.dict("os.environ", env, clear=True), patch("factory.github_app.httpx.post") as mock_post:
        assert get_installation_token() == "ghp_env"
    mock_post.assert_not_called()


def test_a_token_request_can_be_narrowed_to_repositories_and_permissions():
    permissions = {"contents": "write", "metadata": "read"}

    mock_post = _mint(APP_ENV, repositories=["todo-app"], permissions=permissions)

    assert mock_post.call_args.kwargs["json"] == {"repositories": ["todo-app"], "permissions": permissions}


def test_an_unscoped_token_request_sends_no_body():
    mock_post = _mint(APP_ENV)

    assert "json" not in mock_post.call_args.kwargs


def test_classic_pat_warns_loudly(caplog):
    from factory.github_app import warn_if_classic_pat
    with patch.dict("os.environ", {"GITHUB_TOKEN": "ghp_classic"}, clear=True), caplog.at_level("WARNING"):
        warn_if_classic_pat()
    message = caplog.records[-1].getMessage()
    assert "classic" in message and "fine-grained" in message
    assert "ghp_classic" not in message


def test_fine_grained_pat_does_not_warn(caplog):
    from factory.github_app import warn_if_classic_pat
    with patch.dict("os.environ", {"GITHUB_TOKEN": "github_pat_abc"}, clear=True), caplog.at_level("WARNING"):
        warn_if_classic_pat()
    assert not caplog.records


@pytest.mark.parametrize("env, expected", [
    ({"GITHUB_AUTH_MODE": "pat", "GITHUB_TOKEN": "ghp_x"}, "pat"),
    ({"GITHUB_AUTH_MODE": "auto", "GITHUB_TOKEN": "ghp_x"}, "pat"),
    ({"GITHUB_AUTH_MODE": "app", "GITHUB_TOKEN": "ghp_x"}, "app"),
    ({"GITHUB_AUTH_MODE": "auto", "GITHUB_APP_ID": "1", "GITHUB_APP_INSTALLATION_ID": "2",
      "GITHUB_APP_PRIVATE_KEY": "k", "GITHUB_TOKEN": "ghp_x"}, "app"),
])
def test_the_active_auth_mode_follows_the_worker_env(env, expected):
    from factory.github_app import active_auth_mode
    with patch.dict("os.environ", env, clear=True):
        assert active_auth_mode() == expected
