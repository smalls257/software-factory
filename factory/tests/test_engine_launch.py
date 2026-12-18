"""Sensor: every agent step records which engine ran and the option flags it was launched with."""

import json

import pytest

from factory.secrets.chain import set_worker_secret_source
from factory.secrets.mapping_source import MappingSecretSource

from factory import artifact_materializer
from factory.agent_backend import dispatch_role_agent
from factory.tests._engine_toolchains import RUN_TOOLCHAINS
from factory.agents.backends import cli as cli_backend
from factory.agents.backends._cli_stream import CliStreamAccumulator
from factory.agents.backends.pi import PIResult
from factory.engine_launch import capture_engine_launch, engine_launch_evidence, launch_options
from factory.generic_agent_runner import run_generic_agent
from factory.tests.test_generic_agent_setup import (  # noqa: F401  (autouse fixture comes along)
    _capture_pi, _cli_provider, _config, _no_agent_profile,
)

_SKILL = {"name": "triage", "instructions": "SKILL-BODY", "tools": ["read", "grep"],
          "files": [{"path": "SKILL.md", "content": "SKILL-BODY"}]}
_SYSTEM, _TASK = "SYSTEM-PROMPT-TEXT-91", "task-prompt-text-77"


@pytest.fixture(autouse=True)
def _worker_secrets():
    set_worker_secret_source(MappingSecretSource({"my_secret_token": "s3cr3t-value-123"}, kind="env"))
    yield
    set_worker_secret_source(None)


@pytest.fixture(autouse=True)
def _artifact_root(monkeypatch, tmp_path):
    monkeypatch.setattr(artifact_materializer.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))


def _config_with_prompts(provider=None, **extra) -> dict:
    base = _config(**({"provider": provider} if False else {}))
    config = _config(provider, **extra) if provider else base | extra
    return {**config, "system_prompt": _SYSTEM, "task_prompt_template": _TASK,
            "provider_env": {"MY_SECRET_TOKEN": "secret://my_secret_token"}}


@pytest.mark.asyncio
async def test_a_pi_agent_with_a_skill_records_the_skill_flag_and_directory(monkeypatch, tmp_path):
    captured = _capture_pi(monkeypatch)
    config = _config_with_prompts(resolved_artifacts={"skills_docs": [_SKILL]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    launch = result["step_evidence"]["engine_launch"]
    skill_dir = captured["extra_pi_flags"][captured["extra_pi_flags"].index("--skill") + 1]
    assert launch["engine"] == "pi"
    assert launch["flags"][launch["flags"].index("--skill") + 1] == skill_dir


@pytest.mark.asyncio
async def test_the_cli_engine_records_the_plugin_dir(monkeypatch, tmp_path):
    provider, _ = _cli_provider(tmp_path, monkeypatch)
    config = _config_with_prompts(provider, resolved_artifacts={"skills_docs": [_SKILL]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    launch = result["step_evidence"]["engine_launch"]
    assert launch["engine"] == "cli"
    assert "--plugin-dir" in launch["flags"] and "--permission-mode" in launch["flags"]


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ["pi", "cli"])
async def test_prompt_text_and_secrets_never_reach_the_record(monkeypatch, tmp_path, engine):
    provider = None
    if engine == "pi":
        _capture_pi(monkeypatch)
    else:
        provider, _ = _cli_provider(tmp_path, monkeypatch)
    config = _config_with_prompts(provider, resolved_artifacts={"skills_docs": [_SKILL]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    recorded = json.dumps(result["step_evidence"]["engine_launch"])
    for forbidden in (_SYSTEM, _TASK, "s3cr3t-value-123", "SKILL-BODY", "local-key"):
        assert forbidden not in recorded


def test_launch_options_drops_prompts_and_redacts_secret_carrying_flag_values():
    argv = ["cli-stub", "-p", "the task", "--append-system-prompt", "the system", "--model", "m1",
            "--env", "API_KEY=sk-abc", "--header", "Authorization: Bearer xyz", "--api-token", "tok",
            "--plugin-dir", "/tmp/p", "stray positional prompt", "--verbose"]

    flags = launch_options(argv)

    assert flags == ["--model", "m1", "--env", "<redacted>", "--header", "<redacted>",
                     "--api-token", "<redacted>", "--plugin-dir", "/tmp/p", "--verbose"]


def test_launch_options_omits_a_value_that_looks_like_prompt_text():
    assert launch_options(["--foo", "line one\nline two"]) == ["--foo", "<omitted>"]


def test_no_launch_recorded_means_no_evidence():
    with capture_engine_launch() as launch:
        pass
    assert engine_launch_evidence(launch) is None


def test_the_role_recipe_pi_path_records_its_flags():
    def fake_pi(*args, **kwargs):
        return PIResult(text="{}", tokens=1, status="completed", returncode=0, raw_stderr="")

    with capture_engine_launch() as launch:
        dispatch_role_agent("coder", {}, container_id=None, workspace="/w", env={}, pi_runner=fake_pi,
                            extra_pi_flags=["-e", "/repo/ext.ts", "--tools", "read"])

    assert engine_launch_evidence(launch) == {"engine_launch": {
        "engine": "pi", "flags": ["--mode", "rpc", "--no-session", "-e", "/repo/ext.ts", "--tools", "read"]}}


def test_the_role_recipe_cli_path_records_its_flags(monkeypatch):
    seen = {}

    async def fake_process(argv, *args, **kwargs):
        seen["argv"] = argv
        return CliStreamAccumulator().finalize(returncode=0, stderr_lines=[])

    monkeypatch.setattr(cli_backend, "_run_cli_process_async", fake_process)
    monkeypatch.setattr(cli_backend, "_render_recipe", lambda name, params: (_SYSTEM, _TASK))
    monkeypatch.setenv("FACTORY_ISOLATION", "none")

    with capture_engine_launch() as launch:
        dispatch_role_agent("coder", {}, container_id=None, workspace="/tmp",
                            env={"FACTORY_ENGINE": "cli", "PI_MODEL": "m-cli", "FACTORY_ENGINE_BIN": "cli-stub-bin"})

    recorded = engine_launch_evidence(launch)["engine_launch"]
    assert recorded["engine"] == "cli" and "--model" in recorded["flags"]
    assert _SYSTEM not in json.dumps(recorded) and _TASK not in json.dumps(recorded)


def test_a_function_ref_step_carries_the_launch_in_its_evidence():
    from factory.node_executor import _pop_step_evidence

    launch = {"engine": "pi", "flags": ["--tools", "read"]}

    evidence = _pop_step_evidence({}, {"total_tokens": 0, "total_turns": 0}, launch)

    assert evidence == {"engine_launch": launch}
