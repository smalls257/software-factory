"""Verify initialize_cycle_state registers run_id and cleanup_cycle_sandbox unregisters."""
import pytest

from factory.cycle_input import LoopCycleInput
from factory.state import FactoryState


class FakeRegistry:
    """In-memory registry stub that records register/unregister calls."""

    def __init__(self):
        self.registered = []
        self.unregistered = []

    def register(self, run_id):
        self.registered.append(run_id)

    def unregister(self, run_id):
        self.unregistered.append(run_id)

    def is_active(self, run_id):
        return run_id in self.registered and run_id not in self.unregistered

    def active_ids(self):
        return set(self.registered) - set(self.unregistered)

    def is_healthy(self):
        return True


def _make_fake_state():
    return FactoryState(task="desc", repo="o/r", task_id="t1", workspace="/tmp/x", branch="b")


@pytest.mark.asyncio
async def test_initialize_pipeline_registers_run_id(monkeypatch):
    from factory import pipeline_setup

    fake_registry = FakeRegistry()
    monkeypatch.setattr(pipeline_setup, "_run_registry", lambda: fake_registry)
    monkeypatch.setattr(pipeline_setup, "build_initial_state", lambda args: _make_fake_state())
    monkeypatch.setattr(pipeline_setup, "prepare_branch", lambda *a, **kw: None)
    monkeypatch.setattr(pipeline_setup, "collect_sandbox_env", lambda *_a: {})
    monkeypatch.setattr(pipeline_setup, "create_sandbox", lambda **kw: ("container-abc", "/tmp/x"))
    monkeypatch.setattr("factory.observability.get_client", lambda: None)

    inp = LoopCycleInput(
        TaskId="t1",
        RunId="run-ABC",
        PinId="p1",
        ContentHash="h1",
        CycleNumber=0,
        Closure={"entry_node": "coder", "nodes": [], "edges": []},
        Repo="o/r",
        Description="desc",
        RepoUrl="https://x/y.git",
        Stack="dotnet",
        ProviderEnvVars={"OPENAI_API_KEY": "local"},
    )
    await pipeline_setup.initialize_cycle_state(inp)

    assert fake_registry.registered == ["run-ABC"]


@pytest.mark.asyncio
async def test_cleanup_pipeline_unregisters_run_id(monkeypatch):
    from factory import pipeline_setup

    fake_registry = FakeRegistry()
    monkeypatch.setattr(pipeline_setup, "_run_registry", lambda: fake_registry)
    monkeypatch.setattr(pipeline_setup, "destroy_sandbox", lambda *a, **kw: None)
    monkeypatch.setattr("factory.observability.get_client", lambda: None)

    await pipeline_setup.cleanup_cycle_sandbox("container-abc", "/tmp/x", run_id="run-ABC")

    assert fake_registry.unregistered == ["run-ABC"]


@pytest.mark.asyncio
async def test_cleanup_pipeline_unregisters_even_when_destroy_sandbox_raises(monkeypatch):
    from factory import pipeline_setup

    fake_registry = FakeRegistry()

    def raising_destroy(*a, **kw):
        raise RuntimeError("docker kill failed")

    monkeypatch.setattr(pipeline_setup, "_run_registry", lambda: fake_registry)
    monkeypatch.setattr(pipeline_setup, "destroy_sandbox", raising_destroy)

    with pytest.raises(RuntimeError, match="docker kill failed"):
        await pipeline_setup.cleanup_cycle_sandbox("container-abc", "/tmp/x", run_id="run-ABC")

    assert fake_registry.unregistered == ["run-ABC"]


@pytest.mark.asyncio
async def test_cleanup_pipeline_skips_unregister_when_run_id_absent(monkeypatch):
    from factory import pipeline_setup

    fake_registry = FakeRegistry()
    monkeypatch.setattr(pipeline_setup, "_run_registry", lambda: fake_registry)
    monkeypatch.setattr(pipeline_setup, "destroy_sandbox", lambda *a, **kw: None)
    monkeypatch.setattr("factory.observability.get_client", lambda: None)

    await pipeline_setup.cleanup_cycle_sandbox("container-abc", "/tmp/x")

    assert fake_registry.unregistered == []
