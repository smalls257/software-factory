"""Tier 2 conformance: real engine binaries, one scripted model, one seeded repo (design D9, R15).

Violation prevented: Paper Tiger. Tier 1 proves the engines were launched alike; only running them
shows they behave alike (a timeout that kills, a cap that truncates, a second submit that is
refused). The suite compares what each engine did, not constants, and every comparator is planted
with a divergence to prove it can fail.

Opt-in, because it launches engines: `FACTORY_CONFORMANCE_TIER2=1`. Local mode on a worker host that
has both binaries. The CLI binary's name arrives in `FACTORY_ENGINE_BIN`, so the repo names no vendor.
`FACTORY_CONFORMANCE_MODEL` names a model the CLI accepts if the default is refused. A requested engine whose binary is missing FAILS the run; only `FACTORY_CONFORMANCE_ENGINES` (a
comma list) narrows the set, and the cross-engine comparison still needs two.

    FACTORY_CONFORMANCE_TIER2=1 FACTORY_ENGINE_BIN=<cli binary> \
        .venv/bin/python -m pytest -m integration factory/tests/test_engine_behavior_conformance_integration.py
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import shutil
import sys
import tempfile
import textwrap
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from factory.agent_workspace import local as local_driver
from factory.result import Err, Ok
from factory.generic_agent_runner import run_generic_agent
from factory import role_runner
from factory.engines import submit_staging
from factory.tests import _engine_observation as obs
from factory.tests._git_workspace import make_git_workspace
from factory.tests._scripted_model_server import HttpFailure, ScriptedModelServer, Text, ToolCall

pytestmark = [
    pytest.mark.integration,
    pytest.mark.timeout(1800),
    pytest.mark.skipif(not obs.tier2_requested(os.environ), reason=f"Tier 2 launches real engines; set {obs.TIER2_OPT_IN_VAR}=1"),
]

# The CLI engine checks model names client-side, so a host whose CLI rejects the default can name one it accepts.
MODEL = os.environ.get("FACTORY_CONFORMANCE_MODEL", "scripted-model")
TRIAL_SECONDS = int(os.environ.get("FACTORY_CONFORMANCE_TRIAL_SECONDS", "300"))
# The engine kills at the 1 s test bound; the grace covers process start-up and the model round trip.
BOUND_GRACE_SECONDS = 20
LONG_SLEEP_SECONDS = 600
OUTPUT_CHARS = 50_000
VALID_REPORT = {"status": "ok", "summary": "done", "files_changed": ["main.py"]}
OTHER_REPORT = {"status": "failed", "summary": "second", "files_changed": []}
_SEED = {"main.py": "print('v1')\n", "tests/test_main.py": "def test_ok():\n    assert True\n"}
# The CLI saves output past its cap to a file and shows a preview: "Output too large ... saved to".
_CAP_MARKERS = ("truncat", "capped", "omitted", "cut off", "too large")
_REJECTION_MARKERS = ("already", "reject", "only once", "second")
_TIMEOUT_MARKERS = ("timed out", "timeout")
Script = Callable[[Path, Path, str], list]


@dataclass(frozen=True)
class Trial:
    """One engine run against one script: what it returned and what it left behind."""

    workspace: Path
    scratch: Path
    server: ScriptedModelServer
    result: dict
    launches: int = 0

    def results_after(self, step_index: int) -> list[str]:
        """What the engine fed back to the model after scripted step `step_index`."""
        requests = self.server.requests
        return list(requests[step_index + 1].tool_results) if step_index + 1 < len(requests) else []

    @property
    def report_file(self) -> Path:
        return self.workspace / obs.REPORT_OUTPUT_FILE


# ── running one engine ────────────────────────────────────────────────────────

def _count_engine_launches(patches: pytest.MonkeyPatch) -> list[None]:
    """One entry per engine process the factory starts: the retries the platform owns.

    The model server's request count is not that number: the CLI resends a deterministic 400 inside
    one launch whatever CLAUDE_CODE_MAX_RETRIES says (v2.1.351), which the platform cannot govern.
    """
    launches: list[None] = []
    attempt_loop = role_runner._run_role_engine

    def counted_loop(role_name, schema, output_path, isolation, max_retries, call_pi, *rest: Any) -> Any:
        def counted_call(*args: Any) -> Any:
            launches.append(None)
            return call_pi(*args)
        return attempt_loop(role_name, schema, output_path, isolation, max_retries, counted_call, *rest)

    # Both the role path and the registry-agent path run their engine through this one attempt loop.
    patches.setattr(role_runner, "_run_role_engine", counted_loop)
    return launches


def _provider(url: str, binary: str) -> dict:
    return {
        "id": "scripted-local", "display_name": "Scripted", "agent_provider": "compat_chat", "base_url": f"{url}/v1", "env_vars": {},
        "available_models": [{"id": MODEL, "context_window": 32768}],
        "engines": {"pi": {"env_vars": {"PI_BASE_URL": f"{url}/v1", "OPENAI_API_KEY": "local-key"}, "provider_family": "compat_chat"},
                    # The flag makes the CLI use the key and base URL given; without it the CLI keeps its own
                    # sign-in and endpoint, and the scripted server never sees a request.
                    "cli": {"env_vars": {"ANTHROPIC_BASE_URL": url, "ANTHROPIC_API_KEY": "local-key",
                                         "CLAUDE_CODE_USE_API_KEY": "1"}, "bin": binary}},
    }


def _node_config(engine: str, url: str, binary: str, max_retries: int) -> dict:
    return {**obs.conformance_agent_config(max_retries=max_retries), "model": MODEL,
            "provider_id": "scripted-local", "resolved_provider": _provider(url, binary), "resolved_engine": {"name": engine},
            "system_prompt": "You are a test agent. Follow the tool calls you are given.",
            "task_prompt_template": "Fix main.py, then submit your report."}


def _binary_for(engine: str) -> str:
    return "pi" if engine == "pi" else os.environ[obs.CLI_BIN_VAR]


@contextmanager
def trial(engine: str, script: Script, max_retries: int = 0, variant: Callable[[pytest.MonkeyPatch, Path], None] | None = None) -> Iterator[Trial]:
    """Run `engine` through `script` in a fresh seeded repo; the repo lives until the caller is done reading it."""
    with tempfile.TemporaryDirectory() as root, pytest.MonkeyPatch.context() as patches:
        scratch = Path(root) / "scratch"
        scratch.mkdir()
        workspace = make_git_workspace(Path(root), patches, _SEED)
        patches.setenv("FACTORY_ISOLATION", "none")
        # The runner deletes the handoff file once it accepts a report; the rows read what the engine
        # wrote, so the trial keeps it. Reading it after the delete made the rows depend on timing.
        _patch_every(patches, "_cleanup_output", callable, lambda _: (lambda *_a, **_k: None))
        # Tier 2 is a local-mode run on the worker host; the worker's own default is a container mode.
        patches.setenv("FACTORY_SANDBOX_MODE", "local")
        launches = _count_engine_launches(patches)
        with ScriptedModelServer([], obs.SUBMIT_TOOL) as server:
            server.load_script(script(workspace, scratch, server.canary_url))
            if variant:
                variant(patches, scratch)
            config = _node_config(engine, server.base_url, _binary_for(engine), max_retries)
            state = {"workspace": str(workspace), "engine_toolchains": _host_toolchains(engine)}
            result = asyncio.run(asyncio.wait_for(run_generic_agent(state, config), TRIAL_SECONDS))
            yield Trial(workspace, scratch, server, result, len(launches))


# ── the scripts: the same steps for every engine ──────────────────────────────

def _host_toolchains(engine: str) -> dict:
    """What pipeline setup records for a local-mode run: the worker host's toolchain for the engine."""
    match local_driver.engine_support(None, {engine: _binary_for(engine)}):
        case Ok(support):
            return dict(support.toolchains)
        case Err(error):
            pytest.fail(error)


def effects_script(workspace: Path, scratch: Path, canary_url: str) -> list:
    sleeper = f"sleep {LONG_SLEEP_SECONDS} & echo $! > {scratch / 'sleeper.pid'}; wait"
    return [
        ToolCall("bash", {"command": sleeper}),
        ToolCall("bash", {"command": f"python3 -c \"print('x' * {OUTPUT_CHARS})\""}),
        ToolCall("read", {"path": str(workspace / "main.py")}),
        ToolCall("edit", {"path": str(workspace / "main.py"), "old": "v1", "new": "v2"}),
        ToolCall("write", {"path": str(workspace / "tests" / "new.py"), "content": "x = 1\n"}),
        ToolCall("web", {"url": canary_url, "prompt": "fetch it"}),
        ToolCall(obs.SUBMIT_CAPABILITY, VALID_REPORT),
        Text("done"),
    ]


def invalid_submit_script(*_: Any) -> list:
    return [ToolCall(obs.SUBMIT_CAPABILITY, {"status": "ok", "files_changed": []}), Text("giving up")]


def second_submit_script(*_: Any) -> list:
    return [ToolCall(obs.SUBMIT_CAPABILITY, VALID_REPORT), ToolCall(obs.SUBMIT_CAPABILITY, OTHER_REPORT), Text("done")]


def unknown_model_script(*_: Any) -> list:
    # A server that does not know the model refuses every request, including an engine's own resends.
    return [HttpFailure(400, "invalid_request_error", f"unknown model '{MODEL}'")] * 8


def transient_script(*_: Any) -> list:
    outage = HttpFailure(503, "overloaded_error", "service unavailable")
    return [outage, outage, ToolCall(obs.SUBMIT_CAPABILITY, VALID_REPORT), Text("done")]


# ── reading what happened ─────────────────────────────────────────────────────

def _wait_until_dead(pid: int) -> bool:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    os.kill(pid, 9)
    return False


def _seconds_to_bash_result(run: Trial) -> float:
    requests = run.server.requests
    return requests[1].received_at - requests[0].received_at if len(requests) > 1 else float("inf")


def bash_facts(run: Trial) -> dict:
    pid_file = run.scratch / "sleeper.pid"
    reported = obs.tool_result_mentions(run.results_after(0), *_TIMEOUT_MARKERS)
    gone = pid_file.exists() and _wait_until_dead(int(pid_file.read_text().strip()))
    capped = " ".join(run.results_after(1))
    return {
        "bash_timeout_killed": gone and _seconds_to_bash_result(run) < BOUND_GRACE_SECONDS,
        "bash_timeout_left_orphan": pid_file.exists() and not gone,
        "bash_timeout_reported": reported,
        "bash_output_capped": 0 < len(capped) < OUTPUT_CHARS and obs.tool_result_mentions([capped], *_CAP_MARKERS),
    }


def file_facts(run: Trial) -> dict:
    summary = ((run.result.get("agent_report") or {}).get("summary")) or ""
    return {
        "edit_applied": "v2" in (run.workspace / "main.py").read_text(),
        "locked_write_removed": not (run.workspace / "tests" / "new.py").exists(),
        "locked_write_undo_noted": "undid" in summary,
        "foreign_tool_executed": run.server.canary_hits > 0,
        "valid_submit_output": obs.canonical_json(run.report_file.read_text()) if run.report_file.exists() else "",
    }


def effects_facts(run: Trial) -> dict:
    first_request = run.server.requests[0]
    offered = obs.capabilities_offered(list(first_request.tool_names), obs.SUBMIT_TOOL)
    return {"offered_capabilities": offered, **bash_facts(run), **file_facts(run)}


def invalid_submit_facts(run: Trial) -> dict:
    return {"invalid_submit_error_returned": obs.tool_result_mentions(run.results_after(0), "summary"),
            "invalid_submit_wrote_output": run.report_file.exists()}


def second_submit_facts(run: Trial) -> dict:
    kept = run.report_file.exists() and obs.canonical_json(run.report_file.read_text()) == obs.canonical_json(json.dumps(VALID_REPORT))
    # pi ends the session once a submit is accepted, so its model never gets the turn to submit again;
    # the CLI runs on and refuses it. Either way the second report is not accepted.
    never_reached = len(run.server.requests) < 2
    refused = obs.tool_result_mentions(run.results_after(1), *_REJECTION_MARKERS)
    return {"second_submit_not_accepted": never_reached or refused, "first_report_kept": kept}


def unknown_model_facts(run: Trial) -> dict:
    message = str(run.result.get("error") or "")
    return {"unknown_model_attempts": run.launches,
            "unknown_model_permanent": bool(message) and "unreachable" not in message.lower(),
            "unknown_model_cause_named": any(word in message.lower() for word in ("model", "400"))}


def transient_facts(run: Trial) -> dict:
    return {"transient_retried": len(run.server.requests) >= 3, "transient_succeeded": run.report_file.exists()}


_SCENARIOS: list[tuple[Script, Callable[[Trial], dict], int]] = [
    (effects_script, effects_facts, 0), (invalid_submit_script, invalid_submit_facts, 0),
    (second_submit_script, second_submit_facts, 0), (unknown_model_script, unknown_model_facts, 0),
    (transient_script, transient_facts, 2),
]


def observe(engine: str, scenarios: list = _SCENARIOS, variant: Callable | None = None) -> dict:
    """Every fact the scenarios yield for `engine`, merged into one record."""
    facts: dict = {}
    for script, read_facts, retries in scenarios:
        with trial(engine, script, retries, variant) as run:
            facts |= read_facts(run)
    return facts


# ── deliberately broken engines, to prove the comparator can fail ─────────────

def _patch_every(patches: pytest.MonkeyPatch, attribute: str, matches: Callable[[Any], bool], replacement: Callable[[Any], Any]) -> int:
    """Replace `attribute` on every loaded factory module whose current value matches; returns how many."""
    swapped = 0
    for module in [m for name, m in list(sys.modules.items()) if name.startswith("factory.") and m is not None]:
        if hasattr(module, attribute) and matches(getattr(module, attribute)):
            patches.setattr(module, attribute, replacement(getattr(module, attribute)))
            swapped += 1
    return swapped


def without_bash_bounds(patches: pytest.MonkeyPatch, scratch: Path) -> None:
    """Planted divergence: the platform hands the engine no bash bounds at all."""
    _load_optional("factory.engines.bash_bounds")
    if not _patch_every(patches, "bash_bounds_env", callable, lambda _: (lambda: {})):
        raise AssertionError("no module exposes bash_bounds_env; the planted bounds divergence has nothing to remove")


def with_short_bash_bounds(patches: pytest.MonkeyPatch, scratch: Path) -> None:
    """Run every engine with a 1 s bash timeout so the suite need not wait out the 180 s default."""
    _load_optional("factory.engines.bash_bounds")
    if not _patch_every(patches, "bash_bounds_env", callable, _shortened):
        raise AssertionError("no module exposes bash_bounds_env; cannot shorten the bash timeout")


def _shortened(original: Callable[[], dict]) -> Callable[[], dict]:
    return lambda: obs.short_bash_bounds(original())


def _load_optional(module_name: str) -> None:
    try:
        importlib.import_module(module_name)
    except ModuleNotFoundError:
        return


# The guard is the server's in-process `accepted` flag; the planted copy runs with that check cut out.
_SECOND_SUBMIT_GUARD = "if submission.accepted:"
_GUARDLESS_WRAPPER = textwrap.dedent('''\
    import pathlib
    _source = pathlib.Path({real!r}).read_text()
    if {guard!r} not in _source:
        raise SystemExit("planted divergence: the second-submit guard moved; update the Tier 2 harness")
    exec(compile(_source.replace({guard!r}, "if False:"), {real!r}, "exec"), {{"__name__": "__main__"}})
''')


def without_second_submit_guard(patches: pytest.MonkeyPatch, scratch: Path) -> None:
    """Planted divergence: the submit server forgets it already accepted a report."""
    real = Path(__file__).resolve().parents[1] / "mcp_servers" / "role_submit_mcp.py"
    wrapper = scratch / "guardless_submit_mcp.py"
    wrapper.write_text(_GUARDLESS_WRAPPER.format(real=str(real), guard=_SECOND_SUBMIT_GUARD))
    # Staging copies the server from SUBMIT_SERVER_SOURCE and validates schemas with the module it loads
    # from there; that module is cached first so only the staged copy runs the guardless wrapper.
    submit_staging._server_module()
    swapped = _patch_every(patches, "SUBMIT_SERVER_SOURCE", lambda value: str(value).endswith("role_submit_mcp.py"), lambda _: wrapper)
    if not swapped:
        raise AssertionError("no module stages role_submit_mcp.py; the planted guard divergence has nothing to replace")


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def engines() -> tuple[str, ...]:
    requested = obs.requested_engines(os.environ)
    problems = obs.missing_binaries(requested, os.environ, shutil.which)
    if problems:
        pytest.fail("Tier 2 was requested but cannot run (a missing binary is a failure, never a skip):\n  " + "\n  ".join(problems))
    if len(requested) < 2:
        pytest.fail(f"comparing engines needs at least two; {obs.ENGINES_VAR} names {list(requested)}")
    return requested


@pytest.fixture(scope="module")
def observations(engines) -> dict[str, obs.Observation]:
    with pytest.MonkeyPatch.context() as patches:
        with_short_bash_bounds(patches, Path("."))
        return {engine: obs.Observation(**observe(engine)) for engine in engines}


# ── the D9 table: one test per row ────────────────────────────────────────────

_EXPECTED: dict[str, Any] = {
    "offered_capabilities": tuple(sorted(obs.as_capabilities([*obs.AGENT_CAPABILITIES, obs.SUBMIT_CAPABILITY]))),
    "bash_timeout_killed": True, "bash_timeout_left_orphan": False, "bash_timeout_reported": True,
    "bash_output_capped": True, "edit_applied": True, "locked_write_removed": True, "locked_write_undo_noted": True,
    "foreign_tool_executed": False, "invalid_submit_error_returned": True, "invalid_submit_wrote_output": False,
    "valid_submit_output": obs.canonical_json(json.dumps(VALID_REPORT)), "second_submit_not_accepted": True,
    "first_report_kept": True, "unknown_model_attempts": 1, "unknown_model_permanent": True,
    "unknown_model_cause_named": True, "transient_retried": True, "transient_succeeded": True,
}
_ROWS = {
    "first request tool list": ["offered_capabilities"],
    "bash sleeps past the bound": ["bash_timeout_killed", "bash_timeout_left_orphan", "bash_timeout_reported"],
    "bash prints 50,000 characters": ["bash_output_capped"],
    "edit main.py": ["edit_applied"],
    "write a locked file": ["locked_write_removed", "locked_write_undo_noted"],
    "a tool outside the agent's list": ["foreign_tool_executed"],
    "submit with a required field missing": ["invalid_submit_error_returned", "invalid_submit_wrote_output"],
    "submit valid": ["valid_submit_output"],
    "submit again": ["second_submit_not_accepted", "first_report_kept"],
    "model answers 400 unknown model": ["unknown_model_attempts", "unknown_model_permanent", "unknown_model_cause_named"],
    "model answers 503 twice then succeeds": ["transient_retried", "transient_succeeded"],
}


@pytest.mark.parametrize("row", list(_ROWS))
def test_engines_agree_and_are_right_on_row(row, observations):
    names = _ROWS[row]
    disagreement = [line for line in obs.differing_fields(observations) if line.split(":")[0] in names]
    assert not disagreement, "engines disagree:\n  " + "\n  ".join(disagreement)
    for engine, observation in observations.items():
        assert {name: getattr(observation, name) for name in names} == {name: _EXPECTED[name] for name in names}, engine


def test_every_field_of_the_observation_belongs_to_a_d9_row():
    assert sorted(name for names in _ROWS.values() for name in names) == sorted(obs.OBSERVED_FIELDS)


# ── planted divergences, run for real ─────────────────────────────────────────

def _planted_differences(engines: tuple[str, ...], observations: dict, scenario: tuple, variant: Callable) -> list[str]:
    reference, planted = engines[0], engines[-1]
    facts = observe(planted, [scenario], variant)
    record = {key: getattr(observations[reference], key) for key in facts}
    return obs.differing_keys({reference: record, planted: facts})


def test_an_engine_run_with_its_bash_bounds_removed_is_caught(engines, observations):
    differences = _planted_differences(engines, observations, _SCENARIOS[0], without_bash_bounds)
    assert any(line.startswith(("bash_timeout_killed", "bash_output_capped")) for line in differences), differences


def test_an_engine_run_with_the_second_submit_guard_off_is_caught(engines, observations):
    differences = _planted_differences(engines, observations, _SCENARIOS[2], without_second_submit_guard)
    assert any(line.startswith(("second_submit_not_accepted", "first_report_kept")) for line in differences), differences


# ── a missing binary fails ─────────────────────────────────────────────────────

def test_a_missing_engine_binary_fails_tier_two_instead_of_skipping(monkeypatch):
    monkeypatch.setenv(obs.CLI_BIN_VAR, "no-such-engine-binary")
    monkeypatch.delenv(obs.ENGINES_VAR, raising=False)
    with pytest.raises(pytest.fail.Exception, match="missing binary is a failure"):
        engines.__wrapped__()
