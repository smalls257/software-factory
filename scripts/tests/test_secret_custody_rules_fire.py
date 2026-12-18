"""Planted-violation tests for the worker-owned-secrets custody rules.

Violation prevented: Silent Fallback. Each rule is executed against a fixture tree and must fire; a rule
that cannot fail is a guard that guards nothing. Split from test_guardrail_rules_fire.py, which was over
the module-size cap, and reuses its fixture machinery rather than copying it.
"""

from __future__ import annotations

from pathlib import Path

from scripts.tests.test_guardrail_rules_fire import SEMGREP_DIR, _findings_by_path, _planted_repo, _scan

CUSTODY_PACK = SEMGREP_DIR / "factory" / "secret-custody.yaml"


def test_secret_source_env_prefix_is_read_only_inside_the_secrets_package(tmp_path, semgrep_available):
    """FACTORY-SECRETS-R001: S2 pops FACTORY_SECRET_* at startup; a second reader re-leaks them."""
    root = _planted_repo(tmp_path, {
        "factory/nodes/planted.py": 'import os\nKEY = os.environ["FACTORY_SECRET_MODEL_API_KEY"]\n',
        "factory/nodes/planted_get.py": 'import os\nKEY = os.environ.get("FACTORY_SECRET_X")\n',
        "factory/secrets/source.py": 'import os\nPREFIX = os.environ.get("FACTORY_SECRET_X")\n',
        "factory/nodes/clean.py": 'import os\nHOME = os.environ["HOME"]\n',
    })
    fired = _findings_by_path(_scan(CUSTODY_PACK, root), "FACTORY-SECRETS-R001")
    assert fired == {"factory/nodes/planted.py", "factory/nodes/planted_get.py"}


def test_registry_token_route_name_is_banned_in_worker_and_context_service(tmp_path, semgrep_available):
    """FACTORY-SECRETS-R002: the route handed a control-plane GitHub token to the worker."""
    root = _planted_repo(tmp_path, {
        "factory/planted.py": 'URL = "/api/github/registry-token"\n',
        "context-service/src/planted.py": 'URL = f"{base}/api/github/registry-token"\n',
        "factory/clean.py": 'URL = "/api/github/installation-token"\n',
        "orchestrator/notes.py": 'URL = "registry-token"\n',
    })
    fired = _findings_by_path(_scan(CUSTODY_PACK, root), "FACTORY-SECRETS-R002")
    assert fired == {"factory/planted.py", "context-service/src/planted.py"}


def test_literal_secret_in_seed_data_or_migration_fires_but_refs_and_placeholder_do_not(tmp_path, semgrep_available):
    root = _planted_repo(tmp_path, {
        "context-service/migrations/900_bad.sql": """UPDATE providers SET env_vars = '{"MODEL_API_KEY": "abc123"}';\n""",
        "context-service/src/seed_data/bad.json": '{"env_vars": {"MCP_AUTH_TOKEN": "xyz"}}\n',
        "starter-kit/bad.json": '{"headers": {"X_API_SECRET": "xyz"}}\n',
        "context-service/migrations/901_ref.sql": """UPDATE providers SET env_vars = '{"MODEL_API_KEY": "secret://model_api_key"}';\n""",
        "context-service/src/seed_data/local.json": '{"env_vars": {"MODEL_API_KEY": "local"}}\n',
        "context-service/migrations/030_historic.sql": """SELECT '{"MODEL_API_KEY": "abc123"}';\n""",
        "starter-kit/ok.json": '{"max_tokens": "100", "api_key_path": "x"}\n',
        "context-service/migrations/902_flag.sql": """SELECT '{"CLAUDE_CODE_USE_API_KEY": "1", "X_TOKEN": "TRUE"}';\n""",
        "context-service/migrations/903_flaglike.sql": """SELECT '{"MODEL_API_KEY": "10"}';\n""",
    })
    fired = _findings_by_path(_scan(SEMGREP_DIR / "migrations" / "no-literal-secrets.yaml", root), "MIG-SECRETS-R001")
    assert fired == {
        "context-service/migrations/900_bad.sql", "context-service/src/seed_data/bad.json", "starter-kit/bad.json",
        "context-service/migrations/903_flaglike.sql",
    }


def test_helper_session_code_may_not_read_the_github_app_private_key(tmp_path, semgrep_available):
    """ORCH-SEC-R020 (H1): helper containers are agent-reachable; the PEM must not enter them."""
    root = _planted_repo(tmp_path, {
        "orchestrator/src/FactoryOrchestrator.Infrastructure/Process/Planted.cs": 'var k = env["GITHUB_APP_PRIVATE_KEY"];\n',
        "orchestrator/src/FactoryOrchestrator.Infrastructure/Pi/Planted.cs": 'var k = "GITHUB_APP_PRIVATE_KEY_PATH";\n',
        "orchestrator/src/FactoryOrchestrator.Infrastructure/GitHub/Allowed.cs": 'var k = "GITHUB_APP_PRIVATE_KEY";\n',
    })
    fired = _findings_by_path(_scan(SEMGREP_DIR / "orchestrator" / "security.yaml", root), "ORCH-SEC-R020")
    assert fired == {
        "orchestrator/src/FactoryOrchestrator.Infrastructure/Process/Planted.cs",
        "orchestrator/src/FactoryOrchestrator.Infrastructure/Pi/Planted.cs",
    }


def test_retired_secrets_table_rule_ignores_required_secrets_and_secret_exports(tmp_path, semgrep_available):
    """The export tool legitimately names `secret_exports`; only the retired table is banned."""
    root = _planted_repo(tmp_path, {
        "context-service/src/planted.py": 'Q = "SELECT * FROM secrets WHERE id = 1"\n',
        "context-service/src/tools/export_stored_secrets.py": (
            'Q = "SELECT name FROM agents WHERE required_secrets IS NOT NULL"\n'
            'W = "INSERT INTO secret_exports (owner_kind) VALUES (1)"\n'
        ),
    })
    pack = SEMGREP_DIR / "context-service" / "no-direct-secret-db-access.yaml"
    fired = _findings_by_path(_scan(pack, root), "no-direct-secrets-table-sql")
    assert fired == {"context-service/src/planted.py"}


CUSTODY_PACKS = (
    "migrations/no-literal-secrets.yaml",
    "factory/secret-custody.yaml",
    "orchestrator/security.yaml",
    "context-service/no-direct-secret-db-access.yaml",
)


def test_every_custody_pack_has_a_planted_violation_test():
    exercised = Path(__file__).read_text()
    for pack in CUSTODY_PACKS:
        assert (SEMGREP_DIR / pack).exists(), f"missing rule pack {pack}"
        assert Path(pack).name in exercised, f"{pack} has no planted-violation test"
