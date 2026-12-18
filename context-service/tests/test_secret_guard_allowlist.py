"""The write guard stores only refs or known non-secret keys, so an unrecognized key cannot smuggle a credential.

Violation prevented: Leaky Narrative. A key-name heuristic misses names nobody listed; the allowlist makes the
safe shape structural, so a value on an unknown key is refused instead of guessed at.
"""
import pytest
from fastapi import HTTPException

from src.routers.secret_guard import reject_secret_literals


def _refused(env):
    with pytest.raises(HTTPException) as caught:
        reject_secret_literals(env)
    return caught.value


@pytest.mark.parametrize("key", ["ACME_WIDGET_SETTING", "SESSION_BLOB", "X-Custom"])
def test_a_plain_value_on_an_unlisted_key_is_refused_naming_the_key_only(key):
    refusal = _refused({key: "plainvalue"})
    assert refusal.status_code == 422 and key in refusal.detail and "plainvalue" not in refusal.detail


@pytest.mark.parametrize("env", [
    {"OPENAI_BASE_URL": "http://llama:8080/v1"}, {"PI_PROVIDER": "local"}, {"PI_MODEL": "acme3-coder-30b"},
    {"PI_CONTEXT_WINDOW": "32768"}, {"API_KEY": "secret://api_key"}, {"Accept": "application/json"},
    {"MODEL_API_KEY": "local"}, {"ANY_NAME": ""},
])
def test_refs_placeholders_and_known_non_secret_keys_are_stored(env):
    reject_secret_literals(env)


def test_a_url_with_userinfo_is_refused_even_on_an_allowlisted_url_key():
    assert "OPENAI_BASE_URL" in _refused({"OPENAI_BASE_URL": "http://u:p@llama:8080/v1"}).detail
