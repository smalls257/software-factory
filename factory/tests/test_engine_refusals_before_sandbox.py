"""Violation prevented: Silent Fallback and wasted cost. Every refusal of an engine/sandbox pairing
must happen at setup, before `create_sandbox` is reached, so a refused run creates nothing."""
import asyncio
import subprocess

import pytest

from factory import pipeline_setup
from factory.agent_workspace import docker as docker_driver
from factory.cycle_input import LoopCycleInput
from factory.cycle_provider_env import NonRetryableCycleError
from factory.engines.toolchain import ENGINES_LABEL
from factory.tests._pinned_provider_stubs import LOCAL_PROVIDER, agent_node, closure_of

_PI_LABEL = (
    '{"schema":1,"analysis_python":"/usr/bin/python3","engines":{"pi":{"version":"1",'
    '"home":"/sbx/home","artifact_root":"/sbx/home/a"}}}'
)


@pytest.fixture(autouse=True)
def _no_sandbox_may_be_created(monkeypatch):
    def unreachable(**_kw):
        pytest.fail("create_sandbox was reached by a run that should have been refused")

    monkeypatch.setattr(pipeline_setup, "create_sandbox", unreachable)
    monkeypatch.setattr(pipeline_setup, "_sandbox_image", lambda _stack: "sandbox-python:test")
    monkeypatch.setattr(pipeline_setup, "_run_registry", lambda: type("R", (), {"register": lambda s, r: None})())
    monkeypatch.setattr(pipeline_setup, "collect_sandbox_env", lambda *_a: {})
    # Setup writes this variable on the way to a sandbox; setenv (not delenv) makes monkeypatch undo that write.
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "local")


def _run(engine: str, mode: str, provider: dict | None = None) -> None:
    node = agent_node("coder", provider or LOCAL_PROVIDER, "m")
    node["config"]["resolved_engine"] = {"name": engine}
    inp = LoopCycleInput(
        TaskId="t", RunId="r", PinId="p", ContentHash="h", CycleNumber=0, Stack="python",
        Closure=closure_of([node], sandbox_mode=mode), Repo="o/r", RepoUrl="https://example.invalid/o/r.git",
        Description="d", ProviderEnvVars={"PI_MODEL": "m", "PI_PROVIDER": "compat_chat", "OPENAI_API_KEY": "local"},
    )
    asyncio.run(pipeline_setup.initialize_cycle_state(inp))


def _inspect_returning(label: str, calls: list | None = None):
    def fake_run(argv, **_kw):
        (calls if calls is not None else []).append(argv)
        template = argv[argv.index("--format") + 1] if "--format" in argv else ""
        value = label if ENGINES_LABEL in template else ""
        return subprocess.CompletedProcess(argv, 0, stdout=(value or "<no value>") + "\n", stderr="")
    return fake_run


def test_docker_image_declaring_pi_refuses_a_cli_agent(monkeypatch):
    monkeypatch.setattr(docker_driver.subprocess, "run", _inspect_returning(_PI_LABEL))
    with pytest.raises(NonRetryableCycleError, match=r"sandbox image sandbox-python:test declares engines \['pi'\].*'cli'"):
        _run("cli", "docker")


def test_unlabeled_docker_image_is_refused_not_assumed_to_be_pi(monkeypatch):
    monkeypatch.setattr(docker_driver.subprocess, "run", _inspect_returning(""))
    with pytest.raises(NonRetryableCycleError, match="label missing"):
        _run("pi", "docker")


def test_codespaces_refuses_a_pi_agent():
    with pytest.raises(NonRetryableCycleError, match=r"codespaces sandboxes declares engines \['cli'\].*'pi'"):
        _run("pi", "codespaces")


def test_local_refuses_an_engine_whose_binary_is_not_on_the_host(monkeypatch):
    monkeypatch.setenv("FACTORY_ALLOW_LOCAL_SANDBOX", "1")  # the operator opt-in (F-15); this test is about the binary
    monkeypatch.setattr("shutil.which", lambda _name: None)
    provider = {**LOCAL_PROVIDER, "engines": {"cli": {"bin": "agent-cli"}}}
    with pytest.raises(NonRetryableCycleError, match="engine 'cli' binary 'agent-cli' was not found"):
        _run("cli", "local", provider)


def test_the_unreachable_double_is_live(monkeypatch):
    # Proves the guard above can fail: a supported pairing does reach create_sandbox.
    monkeypatch.setattr(docker_driver.subprocess, "run", _inspect_returning(_PI_LABEL))
    with pytest.raises(pytest.fail.Exception, match="create_sandbox was reached"):
        _run("pi", "docker")
