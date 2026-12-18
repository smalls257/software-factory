"""`factory init` generates every infrastructure secret and derives the model URL: no shipped default to leak."""
import pytest

from test_cli_init import REPO_ROOT, _env, _init, _no_gh, _stub_gh


INFRA_PASSWORDS = ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "LANGFUSE_DB_PASSWORD", "LANGFUSE_REDIS_PASSWORD",
                   "LANGFUSE_CLICKHOUSE_PASSWORD", "LANGFUSE_MINIO_PASSWORD")


def test_it_generates_a_distinct_strong_password_for_every_data_store(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)

    assert _init("--owner", "acme").exit_code == 0

    env = _env(checkout / ".env")
    values = [env[key] for key in INFRA_PASSWORDS]
    assert all(len(value) >= 43 for value in values)
    assert len(set(values)) == len(values), "a shared password lets one leaked store open the others"
    assert not {"postgres", "clickhouse", "miniominio", "set-me"} & set(values)


def test_every_variable_compose_requires_is_one_init_generates():
    import re
    from factory_sdk.init_env import GENERATED_SECRETS
    compose = (REPO_ROOT / "docker-compose.yml").read_text()
    # A path init detects and a model-host URL .env.example ships and `--model-host` rewrites: neither is a generated secret.
    required = set(re.findall(r"\$\{([A-Z_]+):\?", compose)) - {"FACTORY_SECRETS_FILE", "LLAMA_CPP_URL"}
    assert required, "compose requires no generated secret; the guard below would be vacuous"
    assert required <= set(GENERATED_SECRETS), required - set(GENERATED_SECRETS)


def test_the_shipped_template_carries_no_publicly_known_secret():
    template = (REPO_ROOT / ".env.example").read_text().splitlines()
    for key in INFRA_PASSWORDS + ("GITHUB_WEBHOOK_SECRET", "JIRA_WEBHOOK_SECRET", "FACTORY_WEBHOOK_SECRET"):
        assert f"{key}=" in template, f"{key} must ship blank so init fills it and compose refuses it when unset"


@pytest.mark.parametrize("model_host,expected", [
    ("192.168.1.50", "http://model-host:8081"),
    ("rig:192.168.1.50", "http://rig:8081"),
])
def test_model_host_points_the_context_service_url_at_the_same_alias(checkout, monkeypatch, model_host, expected):
    # LLAMA_CPP_URL has no shipped default; init derives it so the alias and the URL cannot disagree.
    _no_gh(monkeypatch)

    _init("--model-host", model_host)

    assert _env(checkout / ".env")["LLAMA_CPP_URL"] == expected
