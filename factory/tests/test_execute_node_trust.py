"""Node trust is decided server-side, not from the client function_ref string.

Untrusted (SDK inline) nodes fail closed — they must never be imported and run
in the worker process.
"""
import asyncio

import pytest

import factory.node_executor as ne


def test_untrusted_node_never_runs_in_process(monkeypatch):
    called = {"loaded": False}

    def boom(ref):
        called["loaded"] = True
        raise AssertionError("load_node_function must not run for untrusted nodes")

    monkeypatch.setattr(ne, "load_node_function", boom)
    with pytest.raises(RuntimeError, match="untrusted"):
        asyncio.run(ne.run_cycle_node(
            {},
            run_id="r1",
            node_config={"function_ref": "_user_nodes.classify", "node_type": "agent"},
            execution_trust="untrusted",
        ))
    assert called["loaded"] is False


def test_untrusted_generic_agent_node_also_fails_closed(monkeypatch):
    ran = {"generic": False}

    async def boom_generic(state, config, *, run_id=None):
        ran["generic"] = True
        raise AssertionError("run_generic_agent must not run for untrusted nodes")

    monkeypatch.setattr(ne, "run_generic_agent", boom_generic)
    with pytest.raises(RuntimeError, match="untrusted"):
        asyncio.run(ne.run_cycle_node(
            {},
            run_id="r1",
            node_config={"node_type": "agent", "system_prompt": "x", "task_prompt_template": "y"},
            execution_trust="untrusted",
        ))
    assert ran["generic"] is False


def test_trust_is_not_derived_from_ref_string():
    assert not hasattr(ne, "_is_user_fn_ref")
    assert not hasattr(ne, "_USER_FN_PREFIXES")
