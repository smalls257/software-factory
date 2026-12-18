from factory.result import Ok
import json
import tempfile

import pytest
from factory.tests._pinned_provider_stubs import LOCAL_PROVIDER, stamp_of
from factory.tests._engine_toolchains import RUN_TOOLCHAINS

from factory.tests.test_repo_prompt_files import _sandbox_holding
from factory.agent_report import blocked_error, render_system_prompt
from factory.agents.backends.pi import PIResult
from factory.generic_agent_runner import run_generic_agent
from factory.runtime_artifacts import _ARTIFACT_MARKER
from factory.tests._submitting_pi import host_runs_unisolated, submitting_pi

CONTRACT = {"submit_tool": "submit_coder_report", "output_file": ".pi-output/coder.json"}


async def run_agent(monkeypatch, report, system_prompt="s", workspace=None):
    seen = {}
    workspace = workspace or tempfile.mkdtemp(prefix="agent-report-")
    host_runs_unisolated(monkeypatch)
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))
    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", submitting_pi(json.dumps(report), seen))
    config = {"node_name": "coder", "task_prompt_template": "go", "system_prompt": system_prompt,
              "model": "m", "provider_id": "p", "resolved_provider": LOCAL_PROVIDER, "resolved_engine": stamp_of(LOCAL_PROVIDER), "output_contract": CONTRACT}
    return await run_generic_agent({**RUN_TOOLCHAINS, "workspace": workspace, "task": "add a list"}, config, run_id="r"), seen


@pytest.mark.asyncio
async def test_the_report_reaches_the_loop(monkeypatch):
    patch, _ = await run_agent(monkeypatch, {"verdict": "approve", "summary": "ok"})

    assert patch["agent_report"] == {"verdict": "approve", "summary": "ok"}
    assert "error" not in patch


@pytest.mark.asyncio
async def test_an_agent_that_says_it_cannot_proceed_fails_the_step(monkeypatch):
    patch, _ = await run_agent(monkeypatch, {"status": "cannot_proceed", "summary": "s", "blocker": "no schema"})

    assert patch["error"] == "coder could not finish: no schema"


@pytest.mark.asyncio
async def test_the_system_prompt_is_filled_in_with_the_repositorys_conventions(monkeypatch, tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use tabs.")
    template = "Task: {{ task }}{% if agents_md %} Rules: {{ agents_md }}{% endif %}"

    _, seen = await run_agent(monkeypatch, {"status": "done"}, template, str(tmp_path))

    assert "Task: add a list" in seen["system_prompt"] and "Use tabs." in seen["system_prompt"]
    assert "{{" not in seen["system_prompt"]


def test_skill_text_is_not_treated_as_a_template():
    skill = f"{_ARTIFACT_MARKER}\nuse ${{{{ secrets.TOKEN }}}}"

    assert render_system_prompt("Do {{ task }}\n\n" + skill, {"task": "x"}).endswith(skill)


def test_a_finished_agent_is_not_blocked():
    assert blocked_error("coder", {"status": "done"}) == {}


def test_in_a_sandbox_the_agent_is_told_the_path_it_can_open(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use tabs.")
    template = "Work in {{ workspace }}. {{ agents_md }}"
    state = {**RUN_TOOLCHAINS, "workspace": str(tmp_path), "container_id": "c1"}

    with _sandbox_holding({"AGENTS.md": "Use tabs."}):
        assert render_system_prompt(template, state).startswith("Work in /workspace/repo. ")
        assert "Use tabs." in render_system_prompt(template, state)
    assert str(tmp_path) in render_system_prompt(template, {**RUN_TOOLCHAINS, "workspace": str(tmp_path)})
