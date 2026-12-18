"""Violation prevented: Silent Fallback — a worker's own env must never stand in for a run's declared provider."""
from factory.agents.backends._cli_env import forwarded_sandbox_env
from factory.cycle_input import LoopCycleInput
from factory.cycle_provider_env import discover_provider_env


def test_discover_provider_env_ignores_the_workers_own_credentials(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "ambient-worker-key")
    inp = LoopCycleInput(RunId="r", PinId="p", ContentHash="h", CycleNumber=0, Closure={"nodes": []})
    assert discover_provider_env(inp) == {}


def test_a_checkpointed_provider_env_is_not_trusted_on_resume(monkeypatch):
    inp = LoopCycleInput(RunId="r", PinId="p", ContentHash="h", CycleNumber=0, Closure={"nodes": []},
                         StateJson={"provider_env": {"OPENAI_API_KEY": "stale"}})
    assert discover_provider_env(inp) == {}


def test_sandbox_forwarding_drops_model_and_tracing_credentials_and_the_workers_gh_token():
    env = {"MODEL_API_KEY": "k", "ENGINE_OAUTH_TOKEN": "t", "LANGFUSE_SECRET_KEY": "s",
           "LANGFUSE_INIT_PROJECT_SECRET_KEY": "s2", "GITHUB_TOKEN": "g", "GH_TOKEN": "g2", "PI_MODEL": "m"}
    assert forwarded_sandbox_env(env) == {"GITHUB_TOKEN": "g", "PI_MODEL": "m"}


def test_node_env_does_not_inherit_the_workers_gh_token():
    from factory.provider_binding import node_base_env
    assert node_base_env({"GH_TOKEN": "worker-wide", "PATH": "/bin"}) == {"PATH": "/bin"}


def test_node_env_drops_every_worker_credential_but_keeps_ordinary_vars():
    from factory.provider_binding import node_base_env
    worker = {
        "GITHUB_TOKEN": "pat", "GITHUB_APP_PRIVATE_KEY": "pem", "REVIEWER_GITHUB_APP_PRIVATE_KEY": "pem2",
        "ORCHESTRATOR_API_KEY": "o", "LANGFUSE_SECRET_KEY": "s", "FACTORY_SECRET_MODEL_API_KEY": "m",
        "PATH": "/bin", "LANGFUSE_PUBLIC_KEY": "pk",
    }
    assert node_base_env(worker) == {"PATH": "/bin", "LANGFUSE_PUBLIC_KEY": "pk"}
