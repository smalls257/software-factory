"""The reference grammar and the view that keeps secret literals off every read path."""
from __future__ import annotations

import pytest

from src.core.secret_refs import parse_secret_ref, secret_literal_problem, secret_names_in
from src.core.secret_view import generated_secret_name, present_env, secret_refs_of

SENTINEL = "sentinel-0123456789abcdef0123456789abcdef"


def test_ref_round_trips_and_canonicalizes_case():
    assert parse_secret_ref("secret://Model_API_Key") == "model_api_key"
    assert parse_secret_ref("plain") is None


@pytest.mark.parametrize("bad", ["secret://", "secret://1abc", "secret://a-b"])
def test_malformed_ref_is_refused(bad):
    with pytest.raises(ValueError):
        parse_secret_ref(bad)


@pytest.mark.parametrize("key", ["MODEL_API_KEY", "X_TOKEN", "Authorization"])
def test_literal_on_secret_shaped_key_is_refused_naming_the_key_not_the_value(key):
    problem = secret_literal_problem(key, "hunter2-value")
    assert problem is not None and key in problem
    assert "hunter2-value" not in problem


def test_token_shaped_literal_is_refused_on_any_key():
    assert secret_literal_problem("NOTE", "ghp_" + "a1" * 18) is not None


def test_local_placeholder_and_auth_mode_flag_are_allowed():
    assert secret_literal_problem("MODEL_API_KEY", "local") is None
    assert secret_literal_problem("FACTORY_AUTH_MODE", "ambient_sso") is None


def test_names_in_finds_nested_refs_and_declarations():
    doc = {"a": [{"b": "secret://One"}], "required_secrets": [{"name": "TWO"}]}
    assert secret_names_in(doc) == {"one", "two"}


def test_generated_name_says_where_the_value_came_from():
    assert generated_secret_name("openrouter", "MODEL_API_KEY") == "openrouter_model_api_key"
    assert generated_secret_name("mcp_my-server", "Authorization") == "mcp_my_server_authorization"
    assert generated_secret_name("9lives", "X_KEY").startswith("s_")


def test_present_env_replaces_a_literal_with_a_ref_placeholder_never_the_literal():
    shown = present_env("provider", "hosted", {"MODEL_API_KEY": SENTINEL, "MODEL_HOST": "h", "K": "secret://Mine"})
    assert shown == {"MODEL_API_KEY": "secret://hosted_model_api_key", "MODEL_HOST": "h", "K": "secret://Mine"}
    assert SENTINEL not in str(shown)


def test_present_env_names_mcp_owners_with_the_mcp_prefix():
    shown = present_env("mcp", "gh", {"TOKEN": SENTINEL})
    assert shown == {"TOKEN": "secret://mcp_gh_token"}


def test_secret_refs_of_lists_env_key_to_canonical_name():
    assert secret_refs_of({"MODEL_API_KEY": "secret://Model_Key", "X": "1"}) == [
        {"env_key": "MODEL_API_KEY", "name": "model_key"}]


def test_discovery_env_drops_references_it_cannot_resolve():
    from src.core.secret_view import without_secret_refs
    assert without_secret_refs({"A": "secret://a", "B": "plain"}) == {"B": "plain"}


def test_long_model_name_on_a_non_secret_key_is_not_a_literal_secret():
    assert secret_literal_problem("PI_MODEL", "acme3-coder-30b-a3b-instruct-fp8-dynamic") is None
    assert secret_literal_problem("LANGFUSE_INIT_SESSION_ID", "0123456789abcdef0123456789abcdef") is None


@pytest.mark.parametrize("key,value", [
    ("DATABASE_URL", "postgres://app:s3cr3t@db.internal:5432/app"),
    ("MONGO_URI", "mongodb://u:p@h/db"),
    ("Proxy-Authorization", "Basic dTpw"),
    ("Cookie", "session=abcd1234"),
    ("DB_PASSWD", "hunter2hunter2"),
    ("PROVIDER_PASS", "hunter2hunter2"),
    ("SERVICE_AUTH", "hunter2hunter2"),
    ("PRIVATE_KEY_PEM", "MIIEvQIBADANBgkq"),
    ("MODEL_HOST", "https://svc:pw@llama.internal/v1"),
])
def test_common_credential_carriers_are_refused_naming_the_key_not_the_value(key, value):
    problem = secret_literal_problem(key, value)
    assert problem is not None and key in problem and value not in problem


@pytest.mark.parametrize("key,value", [
    ("MODEL_HOST", "http://llama:8080/v1"), ("REPO_URL", "ssh://git@github.com/acme/app.git"),
    ("FACTORY_AUTH_MODE", "ambient_sso"), ("PI_PROVIDER", "local"),
])
def test_credential_free_urls_and_modes_stay_allowed(key, value):
    assert secret_literal_problem(key, value) is None


@pytest.mark.parametrize("value", ["0", "1", "true", "FALSE", "Yes", "no", "on", "OFF"])
@pytest.mark.parametrize("key", ["CLAUDE_CODE_USE_API_KEY", "X_TOKEN", "NOTE"])
def test_a_plain_flag_is_never_a_secret_under_any_key(key, value):
    from src.core.env_allowlist import unlisted_literal_problem
    assert secret_literal_problem(key, value) is None
    assert unlisted_literal_problem(key, value) is None


def test_a_flag_lookalike_on_a_secret_key_is_still_refused():
    assert secret_literal_problem("MODEL_API_KEY", "2") is not None
