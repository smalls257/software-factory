"""build_role_env must leave provenance on the state object itself.

execute_node runs function_ref nodes in a thread-pool executor over a COPIED
context (temporal_activities/__init__.py:222), so a contextvar set inside is
invisible to the caller. The state object is shared, so a mutation on it is not.
The executor test below is the one that would catch a regression to a contextvar.
"""
from factory.result import Ok
import asyncio
import contextvars
import functools

import pytest

from factory.nodes._shared import build_role_env
from factory.state import FactoryState


@pytest.fixture(autouse=True)
def _no_profile_http(monkeypatch):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))


def test_build_role_env_records_the_binding_on_state():
    state = FactoryState(catalog_model="M-catalog", catalog_provider_id="P-catalog")

    build_role_env("coder", state)

    assert state.resolved_model_binding == {
        "resolved_model": "M-catalog",
        "resolved_provider": "P-catalog",
        "model_source": "catalog",
        "provider_source": "catalog",
    }


def test_build_role_env_still_returns_the_env_mapping():
    state = FactoryState(catalog_model="M-catalog")

    env = build_role_env("coder", state)

    assert env["PI_MODEL"] == "M-catalog"


def test_recorded_binding_survives_the_thread_pool_executor():
    """The exact boundary execute_node crosses: copy_context + run_in_executor."""
    state = FactoryState(catalog_model="M-catalog")

    async def run_it():
        ctx = contextvars.copy_context()
        await asyncio.get_event_loop().run_in_executor(
            None, ctx.run, functools.partial(build_role_env, "coder", state)
        )

    asyncio.run(run_it())

    assert state.resolved_model_binding["resolved_model"] == "M-catalog"


def test_dict_like_state_is_tolerated_without_recording():
    """Some callers pass a plain dict; env resolution must not break for them."""
    env = build_role_env("coder", {"catalog_model": "M-catalog"})

    assert env["PI_MODEL"] == "M-catalog"
