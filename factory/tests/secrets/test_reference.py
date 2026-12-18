"""Secret reference grammar. Violation prevented: Leaky Narrative — a value on a secret-shaped key."""
import pytest

from factory.secrets.reference import parse_secret_ref, secret_literal_problem, secret_names_in

TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


def test_ref_round_trips_and_canonicalizes_case():
    assert parse_secret_ref("secret://Model_API_Key") == "model_api_key"


@pytest.mark.parametrize("value", ["plain", "", None, 7])
def test_non_ref_values_are_not_refs(value):
    assert parse_secret_ref(value) is None


@pytest.mark.parametrize("value", ["secret://", "secret://1abc", "secret://a-b", "secret://" + "a" * 65])
def test_malformed_ref_is_refused(value):
    with pytest.raises(ValueError):
        parse_secret_ref(value)


@pytest.mark.parametrize("key", ["MODEL_API_KEY", "X_TOKEN", "Authorization", "x-api-key", "DB_PASSWORD"])
def test_literal_on_secret_shaped_key_is_refused_naming_the_key_not_the_value(key):
    problem = secret_literal_problem(key, "hunter2-value")
    assert problem is not None and key in problem and "hunter2-value" not in problem


def test_token_shaped_literal_is_refused_on_any_key():
    problem = secret_literal_problem("NOTE", TOKEN)
    assert problem is not None and TOKEN not in problem


@pytest.mark.parametrize("key,value", [
    ("MODEL_API_KEY", "local"), ("MODEL_API_KEY", "secret://model_api_key"),
    ("FACTORY_AUTH_MODE", "ambient_sso"), ("MODEL_HOST", "http://llama:8080/v1"),
    ("SOME_KEY", ""),
])
def test_allowed_values_pass(key, value):
    assert secret_literal_problem(key, value) is None


def test_malformed_ref_on_a_secret_key_is_a_problem_not_an_exception():
    assert "MODEL_API_KEY" in secret_literal_problem("MODEL_API_KEY", "secret://1x")


def test_names_in_finds_nested_refs_and_declared_names():
    doc = {"a": [{"env": {"K": "secret://Model_Key"}}], "required_secrets": [{"name": "SSH_DEPLOY_KEY"}]}
    assert secret_names_in(doc) == frozenset({"model_key", "ssh_deploy_key"})


@pytest.mark.parametrize("key,value", [
    ("PI_MODEL", "acme3-coder-30b-a3b-instruct-fp8-dynamic"),
    ("LANGFUSE_INIT_SESSION_ID", "0123456789abcdef0123456789abcdef"),
])
def test_long_identifiers_on_non_secret_keys_are_not_mistaken_for_keys(key, value):
    assert secret_literal_problem(key, value) is None


def test_long_blob_on_a_secret_shaped_key_is_still_refused():
    assert secret_literal_problem("MODEL_API_KEY", "0123456789abcdef0123456789abcdef") is not None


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
def test_a_plain_flag_is_never_a_secret_under_a_secret_shaped_key(value):
    assert secret_literal_problem("CLAUDE_CODE_USE_API_KEY", value) is None
