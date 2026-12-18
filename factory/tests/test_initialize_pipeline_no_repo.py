"""Regression test: initialize_cycle_state with no RepoUrl uses an isolated temp workspace."""
import asyncio
import os
import tempfile

from factory.cycle_input import LoopCycleInput
from factory.pipeline_setup import initialize_cycle_state


def test_initialize_pipeline_with_no_repo_url_uses_isolated_workspace(monkeypatch):
    monkeypatch.setenv("FACTORY_CONTEXT_SERVICE_URL", "http://does-not-matter")
    monkeypatch.setenv("LANGFUSE_HOST", "http://localhost:9999")

    inp = LoopCycleInput(
        TaskId="00000000-0000-0000-0000-000000000001",
        RunId="00000000-0000-0000-0000-000000000002",
        PinId="00000000-0000-0000-0000-000000000003",
        ContentHash="abc",
        CycleNumber=0,
        Closure={"entry_node": "coder", "nodes": [], "edges": []},
        Repo="owner/repo",
        RepoUrl=None,
        Description="lifecycle-only",
        ProviderEnvVars={"OPENAI_API_KEY": "dummy-key"},
    )

    state = asyncio.run(initialize_cycle_state(inp))
    workspace = state["workspace"]
    assert workspace and os.path.isdir(workspace), f"Expected a real directory, got: {workspace!r}"
    assert workspace.startswith(tempfile.gettempdir()) or workspace.startswith("/tmp"), (
        f"Expected workspace under system temp dir, got: {workspace!r}"
    )
