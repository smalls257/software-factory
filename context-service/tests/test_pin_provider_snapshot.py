"""Pin-time provider snapshot (contract C4), against a stub connection."""
import pytest

from src.core.pin_resolver import RefNotFound
from src.implementations.pin_provider_snapshot import ProviderNotPinnable, snapshot_closure_providers


def _provider(pid, *, active=True, models='[{"id": "m", "context_window": 8}]'):
    return {"id": pid, "display_name": pid.upper(), "agent_provider": "fam", "base_url": f"http://{pid}",
            "env_vars": '{"K": "V"}', "available_models": models, "is_active": active,
            "engines": '{"pi": {"env_vars": {}, "provider_family": "fam"}}'}


class StubConn:
    def __init__(self, providers, default=None):
        self.providers = {p["id"]: p for p in providers}
        self.default = default

    async def fetchrow(self, sql, *params):
        if params:
            return self.providers.get(params[0])
        return self.providers.get(self.default)


def _agent(name, provider_id=None):
    binding = {"provider_id": provider_id, "model": "m"} if provider_id else {"model": "m"}
    return {"id": name, "kind": "agent", "name": name, "config": {"model_binding": binding}}


def _resolved(closure, name):
    return next(n for n in closure["nodes"] if n["name"] == name)["config"]["resolved_provider"]


@pytest.mark.asyncio
async def test_each_agent_is_pinned_to_its_own_bound_provider():
    conn = StubConn([_provider("a"), _provider("b")])
    closure = {"nodes": [_agent("x", "a"), _agent("y", "b")]}
    out = await snapshot_closure_providers(conn, closure)
    assert _resolved(out, "x")["id"] == "a" and _resolved(out, "y")["id"] == "b"
    assert _resolved(out, "y") == {
        "id": "b", "display_name": "B", "agent_provider": "fam", "base_url": "http://b",
        "env_vars": {"K": "V"}, "available_models": [{"id": "m", "context_window": 8}],
        "engines": {"pi": {"env_vars": {}, "provider_family": "fam"}},
    }


@pytest.mark.asyncio
async def test_unbound_agent_gets_the_default_provider():
    conn = StubConn([_provider("d")], default="d")
    out = await snapshot_closure_providers(conn, {"nodes": [_agent("x")]})
    assert _resolved(out, "x")["id"] == "d"


@pytest.mark.asyncio
async def test_nested_loop_agents_are_pinned_too():
    conn = StubConn([_provider("a")])
    inner = {"nodes": [_agent("x", "a")]}
    out = await snapshot_closure_providers(conn, {"nodes": [{"kind": "loop", "name": "l", "closure": inner}]})
    assert _resolved(out["nodes"][0]["closure"], "x")["id"] == "a"


@pytest.mark.asyncio
@pytest.mark.parametrize("providers", [[], [_provider("a", active=False)]])
async def test_missing_or_inactive_provider_names_agent_and_id(providers):
    with pytest.raises(ProviderNotPinnable, match="agent 'x'.*provider 'a'") as err:
        await snapshot_closure_providers(StubConn(providers), {"nodes": [_agent("x", "a")]})
    assert isinstance(err.value, RefNotFound)


@pytest.mark.asyncio
async def test_no_default_provider_fails_the_cut():
    with pytest.raises(ProviderNotPinnable):
        await snapshot_closure_providers(StubConn([]), {"nodes": [_agent("x")]})


@pytest.mark.asyncio
@pytest.mark.parametrize("binding", [None, {}, {"provider_id": "d"}, {"provider_id": "d", "model": ""}])
async def test_agent_with_no_model_is_refused_at_cut(binding):
    from src.implementations.pin_provider_snapshot import AgentModelNotDeclared
    conn = StubConn([_provider("d")], default="d")
    node = {"id": "rev", "kind": "agent", "name": "rev", "config": {"model_binding": binding}}
    with pytest.raises(AgentModelNotDeclared, match="rev") as caught:
        await snapshot_closure_providers(conn, {"nodes": [node]})
    assert isinstance(caught.value, RefNotFound)


@pytest.mark.asyncio
async def test_nested_agent_with_no_model_is_refused_at_cut():
    from src.implementations.pin_provider_snapshot import AgentModelNotDeclared
    conn = StubConn([_provider("d")], default="d")
    inner = {"nodes": [{"id": "tri", "kind": "agent", "name": "tri", "config": {}}]}
    with pytest.raises(AgentModelNotDeclared, match="tri"):
        await snapshot_closure_providers(conn, {"nodes": [{"kind": "loop", "name": "l", "closure": inner}]})
