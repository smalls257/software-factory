"""A loop whose steps work on a repository is refused when the run names none."""

from __future__ import annotations

import pytest

from factory.cycle_provider_env import NonRetryableCycleError
from factory.repository_requirement import nodes_reading_repo, require_repository


def _node(name: str, reads: list[str], closure: dict | None = None) -> dict:
    node = {"name": name, "kind": "action", "config": {"reads": reads}}
    return {**node, "closure": closure} if closure else node


def test_a_loop_that_opens_a_pull_request_is_refused_without_a_repo():
    closure = {"nodes": [_node("coder", ["task"]), _node("open_pull_request", ["repo", "branch"])]}
    with pytest.raises(NonRetryableCycleError, match="open_pull_request"):
        require_repository(closure)


def test_a_loop_with_no_repository_steps_runs_in_a_scratch_directory():
    require_repository({"nodes": [_node("triage", ["task"]), {"name": "agent", "kind": "agent"}]})


def test_nested_loops_are_searched():
    inner = {"nodes": [_node("commit_and_push", ["workspace", "repo"])]}
    assert nodes_reading_repo({"nodes": [_node("sub", [], closure=inner)]}) == ["commit_and_push"]


@pytest.mark.asyncio
async def test_the_run_is_refused_before_a_scratch_directory_is_made(monkeypatch):
    from factory import pipeline_setup
    from factory.cycle_input import LoopCycleInput

    monkeypatch.setattr(pipeline_setup, "provision_scratch_workspace",
                        lambda *a, **k: pytest.fail("a scratch directory was made for a repository loop"))
    inp = LoopCycleInput(
        TaskId="t1", RunId="run-1", PinId="p1", ContentHash="h1", CycleNumber=0,
        Closure={"entry_node": "open_pull_request", "edges": [],
                 "nodes": [_node("open_pull_request", ["repo", "branch"])]},
        Repo="", Description="desc", RepoUrl=None, Stack="python",
        ProviderEnvVars={"OPENAI_API_KEY": "sk-test"},
    )
    with pytest.raises(NonRetryableCycleError, match="names none"):
        await pipeline_setup.initialize_cycle_state(inp)
