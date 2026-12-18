"""A cycle whose pin needs a secret the worker lacks fails at setup with one actionable line.

Split from test_cycle_runner.py, which was over the module-size cap.
"""
import pytest

import factory.cycle_runner as cr
from factory.tests.test_cycle_runner import _OrchestratorStub, _claim


def _worker_holding_no_secrets(monkeypatch) -> None:
    from factory.secrets import preflight
    from factory.secrets.mapping_source import MappingSecretSource

    monkeypatch.setattr("factory.secrets.chain._worker_source", MappingSecretSource({}, kind="env"))
    monkeypatch.setattr(preflight, "github_identity_configured", lambda: False)
    monkeypatch.setenv("FACTORY_WORKER_ID", "factory-worker-1")


@pytest.mark.asyncio
async def test_run_cycle_reports_missing_secret_as_setup_failure(monkeypatch):
    _worker_holding_no_secrets(monkeypatch)
    claim = _claim()
    claim["pin"]["closure"]["required_secrets"] = [{"name": "model_api_key"}]
    stub = _OrchestratorStub()

    outcome = await cr.run_claimed_cycle(claim, stub.client, heartbeat_interval_s=60.0)

    completes = [b for kind, b in stub.events if kind == "complete"]
    assert outcome == "failed" and len(completes) == 1
    assert ("run needs secret(s) model_api_key, which worker factory-worker-1 does not have; "
            "add MODEL_API_KEY=… to the worker secrets file (FACTORY_SECRETS_FILE) or "
            "FACTORY_SECRET_MODEL_API_KEY to its env, then restart the worker") in completes[0]["error"]
