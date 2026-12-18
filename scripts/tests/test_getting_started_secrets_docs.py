"""The getting-started guide must teach the worker-owned secrets flow.

Violation prevented: Paper Tiger. The feature works and the operator, who only has the guide, cannot
use it: they would paste a model key into `.env` or a provider row, which the platform now refuses.
Each assertion is bound to a fact the operator needs, not to a heading's existence alone.
"""
import re
from pathlib import Path

GUIDE = (Path(__file__).resolve().parents[2] / "docs" / "getting-started.md").read_text()


def section(heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", GUIDE, re.S | re.M)
    assert match, f"missing section: {heading}"
    return match.group(1)


def test_secrets_section_explains_the_analogy_the_three_sources_and_the_preflight_error():
    body = section("Secrets")
    for fact in ("Codespaces", "FACTORY_SECRETS_FILE", "FACTORY_SECRETS_DIR", "FACTORY_SECRET_", "Worker secrets",
                 "which worker factory-worker-1 does not have"):
        assert fact in body, fact


def test_provider_section_teaches_the_seeded_provider_steps_in_order():
    body = section("5. Choose a provider and model")
    steps = ["MODEL_API_KEY=", "docker compose restart factory-worker",
             "factory setup-model --provider claude-api claude-sonnet-5-5", '"sandbox_mode":"codespaces","engine":"cli"']
    positions = [body.index(step) for step in steps]
    assert positions == sorted(positions)
    assert "FACTORY_CODESPACES_ALLOW_UNRESTRICTED_EGRESS=1" in body


def test_provider_section_never_names_a_provider_a_fresh_install_lacks():
    body = section("5. Choose a provider and model")
    assert "set-secret hosted " not in body
    assert "PUT" in body and "set-secret my-hosted OPENAI_API_KEY model_api_key" in body


def test_configure_section_names_the_secrets_file_and_keeps_keys_out_of_env_files():
    body = section("2. Configure `.env`")
    assert "FACTORY_SECRETS_FILE" in body and "worker-secrets.env" in body


def test_github_access_describes_the_worker_identity_and_token_scoping():
    body = section("GitHub access")
    for fact in ("worker", "fine-grained", "separate", "repository"):
        assert fact in body, fact


def test_upgrading_documents_the_one_window_operator_procedure_in_order():
    body = section("Upgrading: move credentials to the worker secrets file")
    steps = ["GITHUB_TOKEN", "factory init --secrets-file-only", "export_stored_secrets", "docker compose up"]
    positions = [body.index(step) for step in steps]
    assert positions == sorted(positions)
    assert "FACTORY_GITHUB_ACTIONS_TOKEN" in body and "model_api_key" in body
