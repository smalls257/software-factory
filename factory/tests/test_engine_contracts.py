"""Contract tests for factory.engines: fixtures fit the types, import stays airplane-safe."""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
from pathlib import Path

import pytest

from factory.engines.selection import pinned_engine_stamp
from factory import engines
from factory.engines import (
    ENGINE_NAMES,
    AgentContract,
    EngineBlock,
    EngineSupport,
    EngineToolchain,
    FailureKind,
    LaunchPlan,
    OutputContract,
    ResolvedEngine,
    ToolchainManifest,
)

FIXTURES = Path(__file__).parent / "fixtures" / "engine_contract"
FORBIDDEN_MODULES = ("docker", "redis", "subprocess", "httpx", "requests", "urllib3", "http.client", "socket")


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def _engine_block(raw: dict) -> EngineBlock:
    return EngineBlock(raw.get("env_vars", {}), raw.get("provider_family"), raw.get("bin"))


def _output_contract(raw: dict) -> OutputContract:
    return OutputContract(raw["submit_tool"], raw["output_file"], raw.get("description"), raw.get("schema"))


def _contract_from_neutral(raw: dict) -> AgentContract:
    env = raw["execution_environment"]
    return AgentContract(
        name=raw["name"],
        tools=tuple(raw["skills"]["tools"]),
        output=_output_contract(raw["output_contract"]),
        readonly=tuple(env["readonly"]),
        unix_user=env["unix_user"],
        max_retries=env["max_retries"],
        engines=tuple(env["engines"]),
    )


def test_manifest_fixture_fits_the_dataclasses():
    raw = _load("toolchain_manifest.json")
    toolchains = {name: EngineToolchain(**body) for name, body in raw["engines"].items()}
    manifest = ToolchainManifest(raw["schema"], raw["analysis_python"], toolchains)
    assert set(manifest.engines) <= set(ENGINE_NAMES)
    assert manifest.engines["pi"].mcp_adapter.endswith("index.ts")


def test_provider_fixture_carries_both_engine_blocks():
    raw = _load("provider_both_engines.json")
    blocks = {name: _engine_block(body) for name, body in raw["engines"].items()}
    assert set(blocks) == set(ENGINE_NAMES)
    assert blocks["cli"].bin and blocks["pi"].provider_family


def test_pin_node_fixture_is_stamped_and_snapshots_the_provider():
    config = _load("pin_agent_node.json")["config"]
    stamp = ResolvedEngine(**pinned_engine_stamp(config))
    assert stamp.name in ENGINE_NAMES
    assert stamp.name in config["resolved_provider"]["engines"]
    assert _output_contract(config["output_contract"]).schema


def test_neutral_agent_fixture_builds_an_agent_contract():
    contract = _contract_from_neutral(_load("neutral_agent.json"))
    assert contract.engines == ENGINE_NAMES
    assert contract.output.schema["required"] == ["status", "summary", "files_changed"]


@pytest.mark.parametrize("path", sorted((FIXTURES / "legacy_agents").glob("*.json")), ids=lambda p: p.stem)
def test_legacy_agent_fixture_still_carries_the_pi_only_shape(path: Path):
    raw = json.loads(path.read_text())
    assert raw["skills"]["pi_extension"] and raw["skills"]["pi_tools"]
    assert "schema" not in raw["output_contract"]
    assert OutputContract(raw["output_contract"]["submit_tool"], raw["output_contract"]["output_file"])


def test_four_legacy_agents_are_present():
    names = {p.stem for p in (FIXTURES / "legacy_agents").glob("*.json")}
    assert names == {"coder", "pull_request_reviewer", "test_writer", "ticket_triager"}


def test_importing_engines_pulls_in_no_infrastructure_module():
    probe = (
        "import sys, factory.engines\n"
        f"bad = [m for m in {FORBIDDEN_MODULES!r} if m in sys.modules]\n"
        "print(','.join(bad)); sys.exit(1 if bad else 0)"
    )
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, cwd=FIXTURES.parents[3])
    assert done.returncode == 0, f"infrastructure modules imported: {done.stdout.strip()}{done.stderr}"


def test_types_are_frozen():
    stamp = ResolvedEngine("pi")
    with pytest.raises(dataclasses.FrozenInstanceError):
        stamp.name = "cli"  # type: ignore[misc]
    assert {FailureKind.TRANSIENT.value, FailureKind.PERMANENT.value} == {"transient", "permanent"}
    assert {LaunchPlan, EngineSupport} and engines.ENGINES == {}


def test_the_contract_functions_reach_the_real_slices_not_their_stubs():
    """S0 froze these names with stub bodies; once a slice lands, the contract must call it."""
    from factory.engines import FailureKind, interfaces

    kind = interfaces.classify_failure("cli", "error", [], "[cli:unrecognized_model] Jinja Exception")
    assert kind is FailureKind.PERMANENT
    result = interfaces.engine_support(None, {"cli": "cli-agent"})
    assert result is not None
