"""The consumer half of the pin wire contract, read from the SAME golden the
C# producer test asserts against.

Violation prevented: Silent Fallback at the seam. Incident I1 shipped a
consumer reading `output_contract.get("required")` — a key no registry row has
ever carried — with a test that asserted against `{"required": [...]}`, a shape
the registry never produces. That test proved wiring and zero enforcement.
Reading the golden makes an invented shape impossible: if the consumer reads a
key the producer does not emit, the behaviour assertions below go red.
"""
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN = REPO_ROOT / "scripts" / "gates" / "wire" / "agent_node_config.golden.json"


@pytest.fixture
def node_config() -> dict:
    assert GOLDEN.is_file(), f"missing {GOLDEN} — Task 3 generates it"
    return json.loads(GOLDEN.read_text())


def test_golden_declares_every_column_this_test_checks(node_config):
    """Guard the guard: if the golden ever loses a field, the assertions below
    would pass vacuously against absent data."""
    for key in ("skills", "output_contract", "execution_environment", "params"):
        assert node_config.get(key), f"golden has no populated {key!r} — the rest of this file proves nothing"


def test_execution_environment_reaches_the_isolation_role_config(node_config):
    from factory.generic_agent_runner import generic_role_cfg

    role_cfg = generic_role_cfg(node_config)
    assert role_cfg["unix_user"] == "agent-factory"
    assert role_cfg["readonly"] == ["tests/"]


def test_max_retries_is_read_from_the_pin_not_defaulted(node_config):
    from factory.generic_agent_runner import generic_max_retries

    assert generic_max_retries(node_config) == 2


def test_skills_yields_a_pi_extension_and_unlocks_the_output_file(node_config):
    """I2: without pi_extension there is no `-e` flag, so FACTORY_OUTPUT_FILE
    never exists and the submit tool has nowhere to write."""
    from factory.engines import neutral_agent_contract
    from factory.result import Ok

    match neutral_agent_contract(node_config):
        case Ok(contract):
            assert contract.pi_extension == "factory.pi_extensions.coder"
            assert contract.tools == ("submit_coder_report",)
            assert contract.output.output_file == "coder_report.json"
            assert contract.output.submit_tool == "submit_coder_report"
        case other:
            pytest.fail(f"the pinned coder node must normalize: {other}")


def test_declared_output_contract_rejects_an_empty_object(node_config):
    """The REAL enforcement. The registry carries no field-name list, so this
    schema cannot do field-level validation — what it can do, and what I1
    silently lost, is refuse `{}` from an agent that declared a contract."""
    from pydantic import ValidationError

    from factory.generic_agent_runner import schema_from_output_contract

    schema = schema_from_output_contract(node_config["output_contract"])
    with pytest.raises(ValidationError):
        schema.model_validate({})


def test_undeclared_output_contract_still_accepts_an_empty_object():
    """Action and gate nodes declare no contract; they must not become stricter
    as a side effect of this gate."""
    from factory.generic_agent_runner import schema_from_output_contract

    schema = schema_from_output_contract(None)
    assert schema.model_validate({}) is not None
