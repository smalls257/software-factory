"""Pin-time engine stamp (design D2) and its four refusals (design 4.2). No database."""
import pytest

from src.implementations.pin_engine_snapshot import (
    AgentContractNotNeutral,
    EngineNotSupportedByAgent,
    EngineUnknown,
    ProviderDoesNotServeEngine,
    snapshot_closure_engines,
)
from src.implementations.pin_repository import closure_content_hash

BOTH = {"pi": {"env_vars": {}, "provider_family": "fam"}, "cli": {"env_vars": {}, "bin": "tool"}}
CODER_EXT = "factory/extensions/src/coder.ts"


def _agent(name="coder", *, engines=BOTH, provider="local-llama", **config):
    resolved = {"id": provider, "engines": engines}
    return {"id": name, "kind": "agent", "name": name,
            "config": {"version": 3, "resolved_provider": resolved, **config}}


def _stamp(node):
    return node["config"]["resolved_engine"]


def test_every_agent_node_carries_the_one_engine_nested_loops_included():
    inner = {"nodes": [_agent("inner")]}
    closure = {"nodes": [_agent("a"), {"kind": "action", "name": "x"}, {"kind": "loop", "name": "l", "closure": inner}]}
    out = snapshot_closure_engines(closure, "cli")
    assert _stamp(out["nodes"][0]) == {"name": "cli"}
    assert "config" not in out["nodes"][1]
    assert _stamp(out["nodes"][2]["closure"]["nodes"][0]) == {"name": "cli"}


def test_the_same_closure_with_each_engine_hashes_differently_and_the_same_engine_hashes_alike():
    closure = {"nodes": [_agent()]}
    pi = closure_content_hash(snapshot_closure_engines(closure, "pi"))
    assert pi != closure_content_hash(snapshot_closure_engines(closure, "cli"))
    assert pi == closure_content_hash(snapshot_closure_engines(closure, "pi"))


def test_a_missing_engine_stamps_nothing_and_does_not_check_providers():
    closure = {"nodes": [_agent(engines={})]}
    assert snapshot_closure_engines(closure, None) == closure


@pytest.mark.parametrize("engine", ["claude", "", 7])
def test_an_unknown_engine_is_refused_even_when_the_closure_has_no_agents(engine):
    with pytest.raises(EngineUnknown, match="is not one of \\['pi', 'cli'\\]") as err:
        snapshot_closure_engines({"nodes": []}, engine)
    assert err.value.code == "engine_unknown"


def test_a_provider_without_the_engine_names_provider_and_agent():
    closure = {"nodes": [_agent(engines={"pi": BOTH["pi"]})]}
    with pytest.raises(ProviderDoesNotServeEngine) as err:
        snapshot_closure_engines(closure, "cli")
    assert str(err.value) == "provider 'local-llama' does not serve engine 'cli' (agent 'coder')"
    assert err.value.code == "provider_does_not_serve_engine"


def test_a_provider_with_an_empty_engines_map_serves_nothing():
    with pytest.raises(ProviderDoesNotServeEngine):
        snapshot_closure_engines({"nodes": [_agent(engines={})]}, "pi")


def test_an_agent_that_limits_its_engines_refuses_the_other_one():
    node = _agent(execution_environment={"engines": ["pi"]})
    with pytest.raises(EngineNotSupportedByAgent) as err:
        snapshot_closure_engines({"nodes": [node]}, "cli")
    assert str(err.value) == "agent 'coder' supports engines ['pi']; this run chose 'cli'"
    assert err.value.code == "engine_not_supported_by_agent"


def test_an_agent_that_limits_its_engines_still_runs_on_a_listed_one():
    node = _agent(execution_environment={"engines": ["pi"]})
    assert _stamp(snapshot_closure_engines({"nodes": [node]}, "pi")["nodes"][0]) == {"name": "pi"}


def test_a_custom_extension_without_a_schema_is_refused_on_cli_only():
    node = _agent(skills={"pi_extension": "ext/custom.ts"}, output_contract={"submit_tool": "s"})
    with pytest.raises(AgentContractNotNeutral) as err:
        snapshot_closure_engines({"nodes": [node]}, "cli")
    assert "agent 'coder@3' has a pi-only extension and no output_contract.schema" in str(err.value)
    assert err.value.code == "agent_contract_not_neutral"
    assert _stamp(snapshot_closure_engines({"nodes": [node]}, "pi")["nodes"][0]) == {"name": "pi"}


def test_a_shipped_legacy_extension_runs_on_cli_because_the_worker_holds_its_schema():
    node = _agent(skills={"pi_extension": CODER_EXT}, output_contract={"submit_tool": "s"})
    assert _stamp(snapshot_closure_engines({"nodes": [node]}, "cli")["nodes"][0]) == {"name": "cli"}


def test_a_custom_extension_with_a_schema_is_neutral_enough_for_cli():
    node = _agent(skills={"pi_extension": "ext/custom.ts"}, output_contract={"schema": {"type": "object"}})
    assert _stamp(snapshot_closure_engines({"nodes": [node]}, "cli")["nodes"][0]) == {"name": "cli"}


def test_json_string_columns_are_read_like_decoded_ones():
    node = _agent(execution_environment='{"engines": ["pi"]}')
    with pytest.raises(EngineNotSupportedByAgent):
        snapshot_closure_engines({"nodes": [node]}, "cli")


@pytest.mark.asyncio
async def test_the_cut_reads_the_engine_from_the_run_params(monkeypatch):
    """Wiring: PostgresPinRepository must hand bound_params['engine'] to the stamp."""
    from src.implementations import pin_closure_snapshot as snapshot_module, pin_repository as module

    async def no_cache(*args):
        return None

    async def identity(conn, namespace, closure, **kwargs):
        return closure

    async def providers(conn, closure):
        return closure

    monkeypatch.setattr(module, "warm_cache", no_cache)
    monkeypatch.setattr(module, "resolve_closure", lambda *a, **k: {"nodes": [_agent()]})
    monkeypatch.setattr(snapshot_module, "hydrate_closure_artifacts", identity)
    monkeypatch.setattr(snapshot_module, "snapshot_closure_providers", providers)
    repo = module.PostgresPinRepository(pool=None)

    cut = await repo._resolve_within_transaction(None, "local", {}, {"engine": "cli"})
    assert _stamp(cut["nodes"][0]) == {"name": "cli"}
    preview = await repo._resolve_within_transaction(None, "local", {}, {})
    assert "resolved_engine" not in preview["nodes"][0]["config"]
