"""Violation prevented: Distributed Monolith. The check compares two sets of engine ids; it must
not know which sandbox mode produced the declaration."""
import ast
import inspect

import pytest

from factory.cycle_provider_env import NonRetryableCycleError
from factory.engines import support_check
from factory.engines.support_check import engine_binaries, require_run_supported
from factory.engines.types import EngineSupport, EngineToolchain
from factory.tests._pinned_provider_stubs import LOCAL_PROVIDER, agent_node, closure_of, loop_node

_TC = EngineToolchain(version="1", home="/h", artifact_root="/h/a")


def _stamped(name: str, engine: str, provider: dict | None = None) -> dict:
    node = agent_node(name, provider or LOCAL_PROVIDER, "m")
    node["config"]["resolved_engine"] = {"name": engine}
    return node


def test_an_engine_the_sandbox_declares_passes():
    require_run_supported(closure_of([_stamped("coder", "pi")]), EngineSupport("s", {"pi": _TC}))


def test_an_undeclared_engine_is_refused_naming_source_agent_and_engine():
    with pytest.raises(NonRetryableCycleError) as exc:
        require_run_supported(closure_of([_stamped("coder", "cli")]), EngineSupport("sandbox image X", {"pi": _TC}))
    assert str(exc.value) == "sandbox image X declares engines ['pi']; agent 'coder' is pinned to 'cli'"


def test_a_nested_agent_is_checked_too():
    nested = closure_of([loop_node("inner", [_stamped("deep", "cli")])])
    with pytest.raises(NonRetryableCycleError, match="deep"):
        require_run_supported(nested, EngineSupport("s", {"pi": _TC}))


def test_an_empty_declaration_refuses_every_agent_and_assumes_nothing():
    with pytest.raises(NonRetryableCycleError, match=r"declares engines \[\]"):
        require_run_supported(closure_of([_stamped("coder", "pi")]), EngineSupport("s", {}))


def test_binaries_come_from_the_provider_snapshot_and_pi_is_neutral():
    provider = {**LOCAL_PROVIDER, "engines": {"cli": {"bin": "agent-cli"}}}
    nodes = [_stamped("a", "pi"), _stamped("b", "cli", provider)]
    assert engine_binaries(closure_of(nodes)) == {"pi": "pi", "cli": "agent-cli"}


def test_support_check_has_no_branch_on_a_sandbox_modes_name():
    tree = ast.parse(inspect.getsource(support_check))
    literals = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not literals & {"docker", "local", "codespaces"}
