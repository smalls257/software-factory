"""Violation prevented: Black Box + Leaky Narrative.

A run missing a secret fails before any sandbox exists, and what reaches the sandbox is the value
while what the run carries (state, checkpoints) is the ref.
"""
import pytest

from factory import pipeline_setup
from factory.cycle_input import LoopCycleInput
from factory.secrets import preflight
from factory.secrets.mapping_source import MappingSecretSource

REF_ENV = {"OPENAI_API_KEY": "secret://model_api_key", "PI_BASE_URL": "http://x/v1"}


def _inp(closure=None, **extra) -> LoopCycleInput:
    return LoopCycleInput(
        RunId="r1", PinId="p", ContentHash="h", CycleNumber=0, TaskId="t", Repo="o/r", Description="d",
        RepoUrl="https://example.invalid/o/r.git", Stack="python", ProviderEnvVars=dict(REF_ENV),
        Closure=closure or {"entry_node": "c", "nodes": [], "edges": []}, **extra,
    )


class _Calls(list):
    minted_for: list = []


async def _no_engines(*_a):
    return {}


async def _same_state(state, *_a, **_k):
    return state


async def _prepared(_inp, state, **_k):
    return state


def _stub_sandbox_collaborators(monkeypatch, calls, minted_for: list) -> None:
    def fake_create(**kw):
        calls.append(kw)
        return ("cid", "/ws")

    monkeypatch.setattr(pipeline_setup, "create_sandbox", fake_create)
    monkeypatch.setattr(pipeline_setup, "_require_engines_declared", _no_engines)
    monkeypatch.setattr(pipeline_setup, "_with_resolved_toolchains", _same_state)
    monkeypatch.setattr(pipeline_setup, "_prepare_workspace", _prepared)
    monkeypatch.setattr(pipeline_setup, "collect_sandbox_env", lambda *a, **_k: minted_for.append(a) or {})


@pytest.fixture
def sandbox_calls(monkeypatch):
    calls = _Calls()
    calls.minted_for = []
    _stub_sandbox_collaborators(monkeypatch, calls, calls.minted_for)
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "local")
    monkeypatch.setattr(preflight, "github_identity_configured", lambda: False)
    monkeypatch.setattr("factory.observability.get_client", lambda: None)
    return calls


def _hold(monkeypatch, **values):
    monkeypatch.setattr("factory.secrets.chain._worker_source", MappingSecretSource(values, kind="env"))


@pytest.mark.asyncio
async def test_missing_secret_fails_before_any_sandbox(monkeypatch, sandbox_calls):
    _hold(monkeypatch)
    closure = {"required_secrets": [{"name": "model_api_key", "declared_by": ["provider:hosted#OPENAI_API_KEY"]}]}
    with pytest.raises(preflight.MissingWorkerSecrets, match="model_api_key"):
        await pipeline_setup.initialize_cycle_state(_inp(closure))
    assert sandbox_calls == []


@pytest.mark.asyncio
async def test_sandbox_env_carries_resolved_value_and_state_carries_ref(monkeypatch, sandbox_calls):
    _hold(monkeypatch, model_api_key="resolved-value")
    state = await pipeline_setup.initialize_cycle_state(_inp())
    assert sandbox_calls[0]["env_vars"]["OPENAI_API_KEY"] == "resolved-value"
    assert state.provider_env["OPENAI_API_KEY"] == "secret://model_api_key"


@pytest.mark.asyncio
async def test_loop_declared_secret_reaches_the_sandbox_env_as_upper_name(monkeypatch, sandbox_calls):
    _hold(monkeypatch, model_api_key="v", ssh_deploy_key="ssh-value")
    closure = {"required_secrets": [{"name": "ssh_deploy_key", "declared_by": ["loop:ship@2"]},
                                    {"name": "model_api_key", "declared_by": ["provider:hosted#OPENAI_API_KEY"]}]}
    await pipeline_setup.initialize_cycle_state(_inp(closure))
    env = sandbox_calls[0]["env_vars"]
    assert env["SSH_DEPLOY_KEY"] == "ssh-value"
    assert "MODEL_API_KEY" not in env


@pytest.mark.asyncio
async def test_sandbox_token_is_minted_for_the_run_repo_only(monkeypatch, sandbox_calls):
    _hold(monkeypatch, model_api_key="v")
    await pipeline_setup.initialize_cycle_state(_inp())
    assert sandbox_calls.minted_for == [("o/r",)]


def test_a_loop_declared_platform_secret_never_replaces_the_repo_narrowed_token():
    from factory.secrets.sandbox_env import sandbox_secret_env
    closure = {"required_secrets": [{"name": "github_token", "declared_by": ["loop:x"]}]}
    assert "GITHUB_TOKEN" not in sandbox_secret_env({}, closure)
