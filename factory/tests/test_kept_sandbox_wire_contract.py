"""The keep request and the kept record cross two languages; each side's literal is pinned to the other's source."""

from __future__ import annotations

import ast
import re
from datetime import datetime, timezone
from pathlib import Path

from factory.agent_workspace.kept_sandbox import KEEP_PARAM, KeptSandbox
from factory.cycle_sandbox_keep import with_kept_sandbox
from factory.result import Ok

ROOT = Path(__file__).resolve().parents[2]
ENGINES = ROOT / "context-service/src/core/engines.py"
CONTRACTS = ROOT / "orchestrator/src/FactoryOrchestrator.Api/Controllers/WorkerCycleContracts.cs"
PLACEMENT = ROOT / "orchestrator/src/FactoryOrchestrator.Core/Execution/PlacementSettings.cs"


def _reserved_run_params() -> set[str]:
    for node in ast.parse(ENGINES.read_text()).body:
        target = node.target if isinstance(node, ast.AnnAssign) else None
        if target is not None and getattr(target, "id", "") == "RESERVED_RUN_PARAMS":
            return {c.value for c in ast.walk(node.value) if isinstance(c, ast.Constant)}
    raise AssertionError("RESERVED_RUN_PARAMS not found in context-service engines.py")


def test_the_worker_param_name_is_a_reserved_run_param_of_the_context_service():
    assert KEEP_PARAM in _reserved_run_params()


def test_the_worker_param_name_is_the_one_the_orchestrator_places_runs_by():
    assert f'KeepSandboxOnFailure = "{KEEP_PARAM}"' in PLACEMENT.read_text()


def test_the_complete_payload_key_and_fields_are_the_ones_the_orchestrator_reads():
    csharp = CONTRACTS.read_text()
    payload = with_kept_sandbox({}, Ok(KeptSandbox("cs-1", datetime(2026, 12, 18, tzinfo=timezone.utc))))
    assert set(payload) == {"kept_sandbox"} == set(re.findall(r'JsonPropertyName\("(kept_sandbox)"\)', csharp))
    for field in payload["kept_sandbox"]:
        assert f'JsonPropertyName("{field}")' in csharp


def test_the_orchestrator_answer_key_the_worker_reads_exists_in_the_complete_response():
    from factory.cycle_sandbox_keep import RECORDED_KEY
    assert f'JsonPropertyName("{RECORDED_KEY}")' in CONTRACTS.read_text()


def test_the_display_name_is_the_one_the_orchestrator_rebuilds_from_the_stored_expiry():
    from factory.agent_workspace._codespaces_keep import kept_display_name
    rules = (ROOT / "orchestrator/src/FactoryOrchestrator.Core/Execution/KeptSandboxRules.cs").read_text()
    expires = datetime(2026, 12, 18, 14, 30, 5, tzinfo=timezone.utc)

    assert "yyyyMMdd'T'HHmmss'Z'" in rules and "runId.ToString(\"D\")[..8]" in rules
    assert kept_display_name("0b6f1c1e-aaaa-bbbb-cccc-111122223333", expires) == "kept-until-20261218T143005Z-0b6f1c1e"


def test_the_expiry_sent_is_the_instant_in_the_display_name_whatever_the_clock_zone():
    from datetime import timedelta
    from factory.agent_workspace import _codespaces_keep as keep
    from unittest import mock

    pacific = timezone(timedelta(hours=-8))
    now = datetime(2026, 12, 17, 6, 30, 5, 987654, tzinfo=pacific)  # 14:30:05 UTC
    with mock.patch.object(keep, "scrub_steps", return_value=[]), mock.patch.object(keep, "_rename", wraps=lambda *a: Ok(a)):
        sent_name, sent_expiry = keep.keep_sandbox("cs", "0b6f1c1e-aaaa-bbbb-cccc-111122223333", now=now).value[2:4]
    body = with_kept_sandbox({}, Ok(KeptSandbox("cs", sent_expiry)))["kept_sandbox"]

    assert body["expires_at"] == "2026-12-18T14:30:05Z"
    assert sent_name == "kept-until-20261218T143005Z-0b6f1c1e"
