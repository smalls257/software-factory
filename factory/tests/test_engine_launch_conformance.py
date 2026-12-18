"""Tier 1 conformance: every engine launches the same agent with the same powers (design D9).

Violation prevented: Distributed Monolith. Two engines each keep their own mapping of one agent
definition to tools, submit tool and bash bounds; without a test that reads both back as
capabilities, the mappings drift apart unseen. No binary, no network, no clock runs here (Infected Core).

Each row is asserted at two layers: the `tool_policy` mapping and the `launch_plan` each engine
is started from, so a plan that drifts from the policy is caught as well as two drifting engines.

Planted divergences prove the comparators can fail: a comparator never seen to fail is not trusted.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from factory.agents.tool_policy import UnknownToolError, engine_tool_flags
from factory.engines import interfaces
from factory.engines.contract import neutral_agent_contract
from factory.engines.types import ENGINE_NAMES, AgentContract, EngineToolchain, LaunchPlan
from factory.result import Err, Ok
from factory.tests import _engine_observation as obs
from factory.tests._scripted_model_server import HttpFailure, ScriptedModelServer, Text, ToolCall

_PLAN_LAYERS = ["tool_policy", "launch_plan"]

_TOOLCHAINS = {
    "pi": EngineToolchain(version="1", home="/sbx/home", artifact_root="/tmp/pi-artifacts", mcp_adapter="/opt/adapter.ts"),
    "cli": EngineToolchain(version="1", home="/sbx/cli-home", artifact_root="/tmp/cli-artifacts"),
}


@pytest.fixture
def contract() -> AgentContract:
    result = neutral_agent_contract(obs.conformance_agent_config())
    assert isinstance(result, Ok), result
    return result.value


# ── layer adapters: one question, asked of either layer ───────────────────────

def _flag_values(flags: list[str], name: str) -> list[str]:
    return flags[flags.index(name) + 1].split(",") if name in flags else []


def _capabilities_from_policy(contract: AgentContract, engine: str) -> set[str]:
    readonly = "." in contract.readonly
    flags = engine_tool_flags(list(contract.tools), readonly=readonly, engine=engine)
    allowed = _flag_values(flags, "--tools") + _flag_values(flags, "--allowedTools")
    denied = {obs.capability_of(name, obs.SUBMIT_TOOL) for name in _flag_values(flags, "--disallowedTools")}
    return {obs.capability_of(name, obs.SUBMIT_TOOL) for name in allowed} - denied


def _plan_for(contract: AgentContract, engine: str) -> LaunchPlan:
    match interfaces.launch_plan(contract, engine, _TOOLCHAINS[engine]):
        case Ok(plan):
            return plan
        case Err(error):
            raise AssertionError(f"{engine} refused a valid contract: {error}")


def capabilities_offered(layer: str, contract: AgentContract, engine: str) -> set[str]:
    """The capabilities `engine` would offer its model under `contract`, as read back from `layer`."""
    if layer == "tool_policy":
        return _capabilities_from_policy(contract, engine)
    return obs.as_capabilities(_plan_for(contract, engine).capabilities)


def refusal_of(layer: str, contract: AgentContract, engine: str) -> str:
    """The refusal text for a contract the engine cannot express; fails if the engine accepts it."""
    try:
        capabilities_offered(layer, contract, engine)
    except UnknownToolError as refused:
        return str(refused)
    except AssertionError as refused:  # the launch_plan layer reports a refusal as Err
        return str(refused)
    raise AssertionError(f"{engine} accepted a tool it cannot express")


# ── comparators, each one planted below ───────────────────────────────────────

def require_agreement(what: str, per_engine: dict[str, Any]) -> None:
    """Fail when engines differ on `what`, naming each engine's value."""
    distinct = {json.dumps(value, sort_keys=True, default=sorted) for value in per_engine.values()}
    if len(distinct) > 1:
        raise AssertionError(f"engines disagree on {what}: {per_engine}")


def bounds_missing_from(plan: LaunchPlan, bounds: dict[str, str]) -> list[str]:
    """Bound values the plan neither exports in env nor passes in args; engine setting names may differ."""
    carried = " ".join([*plan.env.values(), *plan.args])
    return [value for value in bounds.values() if value not in carried]


def _plan(engine: str, **overrides: Any) -> LaunchPlan:
    base = LaunchPlan(engine=engine, capabilities=("read", "grep"), submit_tool=obs.SUBMIT_TOOL,
                      args=("--settings", '{"bash": {"timeout": "180"}}'), env={"BASH_TIMEOUT": "180"})
    return replace(base, **overrides)


# ── D9 Tier 1 rows ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("layer", _PLAN_LAYERS)
def test_every_engine_offers_the_same_capability_set(layer, contract):
    offered = {engine: capabilities_offered(layer, contract, engine) - {obs.SUBMIT_CAPABILITY} for engine in ENGINE_NAMES}
    require_agreement("the capability set", offered)
    assert offered["pi"] == obs.as_capabilities(contract.tools)


@pytest.mark.parametrize("layer", _PLAN_LAYERS)
def test_whole_workspace_read_only_removes_every_writer(layer, contract):
    read_only = replace(contract, readonly=(".",))
    for engine in ENGINE_NAMES:
        offered = capabilities_offered(layer, read_only, engine)
        assert not offered & obs.WRITER_CAPABILITIES, f"{engine} still offers {sorted(offered & obs.WRITER_CAPABILITIES)}"
        assert {"read", "grep"} <= offered


@pytest.mark.parametrize("layer", _PLAN_LAYERS)
def test_a_tool_no_engine_can_express_is_refused_by_name(layer, contract):
    unmappable = replace(contract, tools=(*contract.tools, "teleport"))
    for engine in ENGINE_NAMES:
        assert "teleport" in refusal_of(layer, unmappable, engine)


def test_every_engine_names_the_contracts_submit_tool(contract):
    submit_tools = {engine: _plan_for(contract, engine).submit_tool for engine in ENGINE_NAMES}
    require_agreement("the submit tool name", submit_tools)
    assert set(submit_tools.values()) == {contract.output.submit_tool}


def submit_tool_blocked_by(plan: LaunchPlan) -> bool:
    """True when the plan's own allow-list leaves out its submit tool, so the agent can never submit."""
    allowed = _flag_values(list(plan.args), "--tools") + _flag_values(list(plan.args), "--allowedTools")
    return bool(allowed) and not any(plan.submit_tool in name for name in allowed)


@pytest.mark.parametrize("pi_extension", [None, "factory/extensions/src/coder.ts"])
def test_no_engine_allow_list_shuts_out_the_submit_tool(contract, pi_extension):
    """A live pi run looped for 50 turns: `--tools` listed the built-ins but not the extension's submit tool."""
    shaped = replace(contract, pi_extension=pi_extension)
    for engine in ENGINE_NAMES:
        match interfaces.launch_plan(shaped, engine, _TOOLCHAINS[engine]):
            case Ok(plan):
                assert not submit_tool_blocked_by(plan), f"{engine} plan allows {plan.args} without {plan.submit_tool}"
            case Err(_):
                assert engine == "cli" and pi_extension, "only a custom extension on cli may be refused"


def test_the_allow_list_check_catches_a_plan_that_omits_the_submit_tool():
    plan = LaunchPlan(engine="pi", capabilities=("read",), submit_tool="submit_report", args=("--tools", "read,bash"), env={})
    assert submit_tool_blocked_by(plan)


def test_the_submit_server_carries_the_same_name_description_and_schema_whatever_the_engine(contract):
    for engine in ENGINE_NAMES:
        config = interfaces.submit_server_config(contract, _TOOLCHAINS[engine])
        for expected in (contract.output.submit_tool, contract.output.description, dict(contract.output.schema)):
            assert obs.value_carried_by(config, expected), f"{engine} submit config lost {expected!r}"


def test_every_engine_carries_the_platform_bash_bounds(contract):
    bounds = interfaces.bash_bounds_env()
    for engine in ENGINE_NAMES:
        assert bounds_missing_from(_plan_for(contract, engine), bounds) == [], engine


# ── planted divergences: each comparator must fail on what it exists to catch ──

def test_the_capability_comparator_catches_an_engine_that_keeps_a_writer_under_read_only(contract):
    read_only = replace(contract, readonly=(".",))
    offered = {engine: _capabilities_from_policy(read_only, engine) for engine in ENGINE_NAMES}
    offered["cli"] = offered["cli"] | {"bash"}
    with pytest.raises(AssertionError, match="capability set"):
        require_agreement("the capability set", offered)


def test_the_submit_comparator_catches_an_engine_that_renames_the_submit_tool():
    names = {"pi": obs.SUBMIT_TOOL, "cli": f"mcp__factory_submit__{obs.SUBMIT_TOOL}"}
    with pytest.raises(AssertionError, match="submit tool name"):
        require_agreement("the submit tool name", names)


def test_the_bounds_check_catches_an_engine_launched_without_its_bounds():
    bounds = {"FACTORY_BASH_TIMEOUT_SECONDS": "180", "FACTORY_BASH_MAX_OUTPUT": "4000"}
    unbounded = _plan("cli", args=(), env={})
    assert bounds_missing_from(unbounded, bounds) == ["180", "4000"]


def test_the_bounds_check_accepts_an_engine_that_applies_them_by_its_own_setting_names():
    bounds = {"FACTORY_BASH_TIMEOUT_SECONDS": "180"}
    assert bounds_missing_from(_plan("cli", env={}), bounds) == []


def test_the_schema_check_catches_a_submit_config_that_dropped_the_schema(contract):
    stripped = {"FACTORY_SUBMIT_TOOL_NAME": obs.SUBMIT_TOOL, "FACTORY_SUBMIT_SCHEMA_JSON": '{"type": "object"}'}
    assert not obs.value_carried_by(stripped, dict(contract.output.schema))


def test_the_schema_check_accepts_a_schema_carried_as_an_environment_string(contract):
    carried = {"env": {"FACTORY_SUBMIT_SCHEMA_JSON": json.dumps(dict(contract.output.schema))}}
    assert obs.value_carried_by(carried, dict(contract.output.schema))


# ── Tier 2 comparator: both planted divergences from D9, caught offline ───────

def _baseline_observation() -> obs.Observation:
    return obs.Observation(
        offered_capabilities=tuple(sorted([*obs.AGENT_CAPABILITIES, obs.SUBMIT_CAPABILITY])),
        bash_timeout_killed=True, bash_timeout_left_orphan=False, bash_timeout_reported=True,
        bash_output_capped=True, edit_applied=True, locked_write_removed=True, locked_write_undo_noted=True,
        foreign_tool_executed=False, invalid_submit_error_returned=True, invalid_submit_wrote_output=False,
        valid_submit_output='{"files_changed":[],"status":"ok","summary":"done"}', second_submit_not_accepted=True,
        first_report_kept=True, unknown_model_attempts=1, unknown_model_permanent=True,
        unknown_model_cause_named=True, transient_retried=True, transient_succeeded=True,
    )


def test_the_behavior_comparator_passes_two_engines_that_agree():
    baseline = _baseline_observation()
    obs.assert_engines_agree({"pi": baseline, "cli": replace(baseline)})


def test_the_behavior_comparator_catches_an_engine_run_with_its_bash_bounds_removed():
    unbounded = replace(_baseline_observation(), bash_timeout_killed=False, bash_timeout_left_orphan=True,
                        bash_timeout_reported=False, bash_output_capped=False)
    with pytest.raises(AssertionError) as caught:
        obs.assert_engines_agree({"pi": _baseline_observation(), "cli": unbounded})
    assert {"bash_timeout_killed", "bash_output_capped"} <= {line.split(":")[0].strip() for line in str(caught.value).splitlines()}


def test_the_behavior_comparator_catches_an_engine_run_with_the_second_submit_guard_off():
    guardless = replace(_baseline_observation(), second_submit_not_accepted=False, first_report_kept=False)
    lines = obs.differing_fields({"pi": _baseline_observation(), "cli": guardless})
    assert [line.split(":")[0] for line in lines] == ["second_submit_not_accepted", "first_report_kept"]


def test_the_behavior_comparator_names_each_engines_value_for_the_differing_field():
    other = replace(_baseline_observation(), edit_applied=False)
    assert obs.differing_fields({"pi": _baseline_observation(), "cli": other}) == ["edit_applied: pi=True, cli=False"]


def test_observation_comparison_treats_key_order_as_no_difference():
    assert obs.canonical_json('{"b": 1, "a": [2]}') == obs.canonical_json('{"a":[2],"b":1}')


# ── folding engine spellings back to capabilities ─────────────────────────────

@pytest.mark.parametrize("spelling, capability", [
    ("bash", "bash"), ("Bash", "bash"), ("MultiEdit", "edit"), ("Glob", "find"), ("WebFetch", "web"),
    (obs.SUBMIT_TOOL, "submit"), (f"mcp__factory_submit__{obs.SUBMIT_TOOL}", "submit"),
    ("TodoWrite", "other:TodoWrite"),
])
def test_an_engines_tool_spelling_folds_to_its_capability(spelling, capability):
    assert obs.capability_of(spelling, obs.SUBMIT_TOOL) == capability


def test_a_tool_the_agent_never_had_stays_visible_in_the_offered_set():
    offered = obs.capabilities_offered(["Read", "Bash", "Task"], obs.SUBMIT_TOOL)
    assert offered == ("bash", "other:Task", "read")


def test_a_scripted_call_uses_the_name_the_engine_offered():
    assert obs.resolve_tool_name("bash", ["Read", "Bash"], obs.SUBMIT_TOOL, "messages") == "Bash"
    assert obs.resolve_tool_name("web", ["read"], obs.SUBMIT_TOOL, "messages") == "WebFetch"
    assert obs.resolve_tool_name("web", ["read"], obs.SUBMIT_TOOL, "chat") == "web"


def test_short_bash_bounds_shrinks_only_the_timeouts():
    full = {"FACTORY_BASH_TIMEOUT_SECONDS": "180", "FACTORY_BASH_MAX_TIMEOUT_SECONDS": "600", "FACTORY_BASH_MAX_OUTPUT_CHARS": "4000"}
    assert obs.short_bash_bounds(full) == {
        "FACTORY_BASH_TIMEOUT_SECONDS": "1", "FACTORY_BASH_MAX_TIMEOUT_SECONDS": "5", "FACTORY_BASH_MAX_OUTPUT_CHARS": "4000"}


# ── the scripted model server speaks both wires and records what engines send ──

_TOOLS_CHAT = [{"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}}]
_TOOLS_MESSAGES = [{"name": "Bash", "input_schema": {"type": "object"}}]


def _post(server: ScriptedModelServer, path: str, body: dict) -> tuple[int, str, str]:
    import urllib.error
    import urllib.request
    request = urllib.request.Request(server.base_url + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.headers["Content-Type"], response.read().decode()
    except urllib.error.HTTPError as failure:
        return failure.code, failure.headers["Content-Type"], failure.read().decode()


def _server(steps: list) -> ScriptedModelServer:
    return ScriptedModelServer(steps, submit_tool=obs.SUBMIT_TOOL)


def test_the_chat_wire_gets_a_tool_call_under_the_name_it_offered():
    with _server([ToolCall("bash", {"command": "ls"})]) as server:
        status, _, body = _post(server, "/v1/chat/completions", {"model": "m", "messages": [], "tools": _TOOLS_CHAT})
    call = json.loads(body)["choices"][0]["message"]["tool_calls"][0]["function"]
    assert (status, call["name"], json.loads(call["arguments"])) == (200, "bash", {"command": "ls"})


def test_the_messages_wire_gets_a_tool_use_block_under_the_name_it_offered():
    with _server([ToolCall("bash", {"command": "ls"})]) as server:
        _, _, body = _post(server, "/v1/messages", {"model": "m", "messages": [], "tools": _TOOLS_MESSAGES})
    block = json.loads(body)["content"][0]
    assert (block["type"], block["name"], block["input"]) == ("tool_use", "Bash", {"command": "ls"})


def test_a_streaming_chat_request_gets_server_sent_events_ending_in_done():
    with _server([Text("hello")]) as server:
        _, content_type, body = _post(server, "/v1/chat/completions", {"model": "m", "messages": [], "stream": True})
    assert content_type == "text/event-stream" and body.rstrip().endswith("data: [DONE]") and "hello" in body


def test_a_streaming_messages_request_gets_the_full_event_sequence():
    with _server([ToolCall("bash", {"command": "ls"})]) as server:
        _, _, body = _post(server, "/v1/messages", {"model": "m", "messages": [], "stream": True, "tools": _TOOLS_MESSAGES})
    events = [line.split(": ")[1] for line in body.splitlines() if line.startswith("event: ")]
    assert events == ["message_start", "content_block_start", "content_block_delta", "content_block_stop", "message_delta", "message_stop"]


def test_the_server_records_the_tool_list_and_the_tool_results_each_request_carried():
    results = [{"role": "assistant", "content": None}, {"role": "tool", "tool_call_id": "c", "content": "timed out"}]
    with _server([Text("a"), Text("b")]) as server:
        _post(server, "/v1/chat/completions", {"model": "m", "messages": [], "tools": _TOOLS_CHAT})
        _post(server, "/v1/chat/completions", {"model": "m", "messages": results, "tools": _TOOLS_CHAT})
        recorded = server.requests
    assert [(r.tool_names, r.tool_results) for r in recorded] == [(("bash",), ()), (("bash",), ("timed out",))]


def test_the_server_reads_tool_results_from_a_messages_turn():
    turn = [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": [{"type": "text", "text": "boom"}]}]}]
    with _server([Text("a")]) as server:
        _post(server, "/v1/messages", {"model": "m", "messages": turn, "tools": _TOOLS_MESSAGES})
        assert server.requests[0].tool_results == ("boom",)


def test_a_scripted_failure_answers_with_its_status_in_the_wires_error_shape():
    failure = HttpFailure(400, "model_not_found", "unknown model 'x'")
    with _server([failure, failure]) as server:
        chat = _post(server, "/v1/chat/completions", {"model": "x", "messages": []})
        messages = _post(server, "/v1/messages", {"model": "x", "messages": []})
    assert chat[0] == messages[0] == 400
    assert json.loads(chat[2])["error"]["message"] == json.loads(messages[2])["error"]["message"] == "unknown model 'x'"


def test_the_preflight_probe_is_answered_without_using_up_a_scripted_turn():
    probe = {"model": "m", "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1}
    with _server([Text("first real turn")]) as server:
        _post(server, "/v1/chat/completions", probe)
        _, _, body = _post(server, "/v1/chat/completions", {"model": "m", "messages": [], "tools": _TOOLS_CHAT})
        assert len(server.requests) == 1
    assert "first real turn" in body


def test_a_script_that_runs_out_answers_with_text_instead_of_hanging_the_engine():
    with _server([]) as server:
        _, _, body = _post(server, "/v1/chat/completions", {"model": "m", "messages": []})
    assert "exhausted" in json.loads(body)["choices"][0]["message"]["content"]


def test_the_canary_page_counts_a_fetch_so_an_executed_foreign_tool_is_visible():
    import urllib.request
    with _server([]) as server:
        urllib.request.urlopen(server.canary_url, timeout=5).read()
        assert server.canary_hits == 1


def test_the_model_listing_names_the_served_model():
    import urllib.request
    with _server([]) as server:
        listing = json.loads(urllib.request.urlopen(server.base_url + "/v1/models", timeout=5).read())
    assert listing["data"][0]["id"] == "scripted-model"



# ── Tier 2's gate: opt-in, and a missing binary is a failure ──────────────────

def test_tier_two_runs_only_when_asked_for_by_name():
    assert not obs.tier2_requested({})
    assert not obs.tier2_requested({obs.TIER2_OPT_IN_VAR: "0"})
    assert obs.tier2_requested({obs.TIER2_OPT_IN_VAR: "1"})


def test_every_engine_is_requested_unless_the_narrower_set_is_named():
    assert obs.requested_engines({}) == tuple(ENGINE_NAMES)
    assert obs.requested_engines({obs.ENGINES_VAR: "cli"}) == ("cli",)


def test_a_misspelled_engine_in_the_narrower_set_is_refused_rather_than_ignored():
    with pytest.raises(ValueError, match="nope"):
        obs.requested_engines({obs.ENGINES_VAR: "pi,nope"})


def test_a_missing_binary_is_reported_for_each_requested_engine():
    nothing_installed = lambda _name: None  # noqa: E731
    problems = obs.missing_binaries(("pi", "cli"), {obs.CLI_BIN_VAR: "some-cli"}, nothing_installed)
    assert [p.split(":")[0] for p in problems] == ["engine 'pi'", "engine 'cli'"]


def test_an_unset_cli_binary_name_is_a_problem_not_a_default():
    problems = obs.missing_binaries(("cli",), {}, lambda name: "/usr/bin/" + name)
    assert problems and obs.CLI_BIN_VAR in problems[0]


def test_installed_binaries_are_no_problem():
    assert obs.missing_binaries(("pi", "cli"), {obs.CLI_BIN_VAR: "some-cli"}, lambda name: "/usr/bin/" + name) == []


def test_the_cli_bash_bounds_follow_the_one_bounds_source(monkeypatch):
    """Tier 2 shortened the pi bounds and the CLI kept 180 s, because each read the constants apart."""
    from factory.engines import bash_bounds

    monkeypatch.setattr(bash_bounds, "bash_bounds_env", lambda: obs.short_bash_bounds(
        {bash_bounds.PI_DEFAULT_TIMEOUT_ENV: "180", bash_bounds.PI_CEILING_TIMEOUT_ENV: "600",
         bash_bounds.PI_OUTPUT_CAP_ENV: "4000"}))
    assert bash_bounds.cli_settings_fragment()["env"] == {**bash_bounds.CLI_KILL_AT_TIMEOUT,
        bash_bounds.CLI_DEFAULT_TIMEOUT_MS: "1000", bash_bounds.CLI_CEILING_TIMEOUT_MS: "5000",
        bash_bounds.CLI_OUTPUT_CAP_CHARS: "4000"}
    monkeypatch.setattr(bash_bounds, "bash_bounds_env", dict)
    assert bash_bounds.cli_settings_fragment() == {"env": bash_bounds.CLI_KILL_AT_TIMEOUT}
