"""Credential URLs and unlisted PI_ keys cannot be stored under a key that looks harmless.

Violation prevented: Leaky Narrative. A `*_host` or `*_base_url` key was trusted by name, and the URL
checks only caught the narrowest spellings, so a credential could ride into every pin on such a key.
"""
import pytest

from src.core.env_allowlist import unlisted_literal_problem
from src.core.secret_view import env_literal_problem

CREDENTIAL_URLS = [
    "https://h/v1?access_token=abcdef",
    "https://h/v1?api-key=abcdef",
    "https://h/v1?key=abcdef",
    "https://h/v1?x=1&client_secret=abcdef",
    "https://h/cb#access_token=abcdef",
    "postgres://u:pa/ss@h/db",
    "postgres://u:pa#ss@h/db",
]
HARMLESS_URLS = [
    "https://h/v1?page=2", "https://h:8080/x/@scope/pkg", "ssh://git@github.com/acme/app.git",
    "http://llama:8080/v1", "https://h/v1?monitor=1&author=ann",
]


@pytest.mark.parametrize("url", CREDENTIAL_URLS)
def test_a_credential_url_is_refused_even_on_a_base_url_key(url):
    assert "X_BASE_URL" in (env_literal_problem({"X_BASE_URL": url}) or "")


@pytest.mark.parametrize("url", HARMLESS_URLS)
def test_a_url_without_a_credential_stays_storable(url):
    assert env_literal_problem({"X_BASE_URL": url}) is None


@pytest.mark.parametrize("key", ["PI_FOO", "PI_ANYTHING_ELSE", "pi_session_blob"])
def test_an_unlisted_pi_key_may_not_hold_a_plain_value(key):
    assert unlisted_literal_problem(key, "hunter2hunter2") is not None


@pytest.mark.parametrize("key", ["PI_PROVIDER", "PI_MODEL", "PI_BASE_URL", "PI_CONTEXT_WINDOW", "PI_TIMEOUT_SECONDS"])
def test_the_listed_pi_settings_stay_storable(key):
    assert unlisted_literal_problem(key, "32768") is None
