"""Each engine's launch plan, the dispatch to it, and the setup that asks instead of branching (design D4, 4.5, 7)."""

import re
from dataclasses import replace
from pathlib import Path

import pytest

from factory.cycle_provider_env import NonRetryableCycleError
from factory.engines import interfaces
from factory.engines import pi_launch
from factory.engines.launch import launch_plan
from factory.engines.node_launch import run_toolchain
from factory.engines.types import OUTPUT_FILE_ENV, AgentContract, OutputContract
from factory.result import Err, Ok
from factory.tests._engine_toolchains import BASH_BOUNDS, CLI_TOOLCHAIN, PI_TOOLCHAIN, RUN_TOOLCHAINS

_ROOT = Path(__file__).resolve().parents[1]
_SCHEMA = {"type": "object", "required": ["status"], "properties": {"status": {"type": "string"}}}
_OUTPUT = OutputContract(submit_tool="submit_x", output_file=".pi-output/x.json", schema=_SCHEMA)


def _contract(**changes) -> AgentContract:
    return replace(AgentContract(name="coder", tools=("read", "bash", "edit"), output=_OUTPUT), **changes)


def _plan(engine, toolchain, **changes):
    match interfaces.launch_plan(_contract(**changes), engine, toolchain):
        case Ok(plan):
            return plan
        case Err(error):
            pytest.fail(error)


def test_the_interface_stub_delegates_to_the_engine_it_was_asked_for():
    assert _plan("pi", PI_TOOLCHAIN).engine == "pi"
    assert _plan("cli", CLI_TOOLCHAIN).engine == "cli"


def test_both_engines_offer_the_same_capabilities_and_carry_the_same_bash_bounds():
    pi, cli = _plan("pi", PI_TOOLCHAIN), _plan("cli", CLI_TOOLCHAIN)
    assert pi.capabilities == cli.capabilities == ("read", "bash", "edit")
    assert {k: pi.env[k] for k in BASH_BOUNDS} == {k: cli.env[k] for k in BASH_BOUNDS} == BASH_BOUNDS


def test_whole_workspace_read_only_removes_every_writer_on_both_engines():
    pi = _plan("pi", PI_TOOLCHAIN, readonly=(".",))
    cli = _plan("cli", CLI_TOOLCHAIN, readonly=(".",))
    assert pi.capabilities == cli.capabilities == ("read",)
    assert pi.args[pi.args.index("--tools") + 1] == "read,submit_x"


def test_pi_refuses_a_submit_server_its_toolchain_cannot_load():
    """Without the MCP adapter the submit server never loads and the agent loops to its turn budget."""
    refused = pi_launch.plan(_contract(), replace(PI_TOOLCHAIN, mcp_adapter=None))
    assert isinstance(refused, Err) and "no MCP adapter" in refused.error


def test_pi_loads_every_extension_by_name_with_discovery_off():
    args = _plan("pi", PI_TOOLCHAIN).args
    assert args[0] == "--no-extensions"
    assert args[args.index(PI_TOOLCHAIN.mcp_adapter) - 1] == "-e"


def test_pi_names_the_mcp_adapter_from_the_toolchain_and_allows_its_gateway_tool():
    plan = _plan("pi", PI_TOOLCHAIN, pi_extension="extensions/mine.ts")
    assert PI_TOOLCHAIN.mcp_adapter in plan.args
    assert plan.args[plan.args.index("--tools") + 1] == "read,bash,edit,submit_x"


def test_pi_without_an_adapter_in_its_toolchain_offers_none():
    plan = _plan("pi", replace(PI_TOOLCHAIN, mcp_adapter=None), pi_extension="extensions/mine.ts")
    assert "mcp" not in plan.args[plan.args.index("--tools") + 1].split(",")
    assert not [arg for arg in plan.args if "mcp-adapter" in arg]


def test_the_submit_file_is_carried_workspace_relative_for_the_caller_to_anchor():
    assert _plan("cli", CLI_TOOLCHAIN).env[OUTPUT_FILE_ENV] == ".pi-output/x.json"
    assert _plan("pi", PI_TOOLCHAIN, pi_extension="extensions/mine.ts").env[OUTPUT_FILE_ENV] == ".pi-output/x.json"


@pytest.mark.parametrize("engine,toolchain", [("pi", PI_TOOLCHAIN), ("cli", CLI_TOOLCHAIN)])
def test_a_tool_the_engine_cannot_express_is_an_err_naming_it(engine, toolchain):
    match launch_plan(_contract(tools=("telepathy",)), engine, toolchain):
        case Err(error):
            assert "telepathy" in error
        case Ok(_):
            pytest.fail("an unmappable tool must not become a plan")


def test_a_custom_extension_gets_a_plan_on_pi_and_an_err_on_cli():
    custom = _contract(pi_extension="extensions/mine.ts", output=OutputContract("submit_x", ".pi-output/x.json"))
    assert isinstance(launch_plan(custom, "pi", PI_TOOLCHAIN), Ok)
    match launch_plan(custom, "cli", CLI_TOOLCHAIN):
        case Err(error):
            assert error.startswith("agent_contract_not_neutral") and "extensions/mine.ts" in error
        case Ok(_):
            pytest.fail("cli must refuse a contract it cannot honor, not drop it")


def test_a_custom_extension_that_declares_its_schema_is_honorable_on_cli():
    assert isinstance(launch_plan(_contract(pi_extension="extensions/mine.ts"), "cli", CLI_TOOLCHAIN), Ok)


def test_an_agent_pinned_to_other_engines_is_refused_before_a_plan_is_built():
    match launch_plan(_contract(engines=("pi",)), "cli", CLI_TOOLCHAIN):
        case Err(error):
            assert "coder" in error and "'cli'" in error
        case Ok(_):
            pytest.fail("the engines constraint must hold")


def test_an_engine_with_no_launch_module_is_an_err_not_a_keyerror():
    assert isinstance(launch_plan(_contract(), "gpu", CLI_TOOLCHAIN), Err)


def test_a_run_whose_sandbox_declared_no_toolchain_for_the_engine_stops_loudly():
    with pytest.raises(NonRetryableCycleError, match="declares no 'cli' toolchain"):
        run_toolchain({"engine_toolchains": {"pi": PI_TOOLCHAIN}}, "cli")


def test_a_toolchain_that_arrived_as_plain_data_is_read_as_one():
    state = {"engine_toolchains": {"pi": {"version": "1", "home": "/h", "artifact_root": "/a"}}}
    assert run_toolchain(state, "pi").artifact_root == "/a"


@pytest.mark.parametrize("name", ["generic_agent_setup.py", "generic_agent_runner.py", "engines/node_launch.py"])
def test_the_setup_path_asks_for_a_plan_and_never_branches_on_the_engine(name):
    assert not re.search(r'should_use_cli_engine|engine\s*[=!]=|[=!]= "(cli|pi)"', (_ROOT / name).read_text())


def test_the_setup_module_stays_under_the_size_that_warns():
    assert len((_ROOT / "generic_agent_setup.py").read_text().splitlines()) < 200


def _adapter_registered_name(tool: str, server: str, tool_prefix: str) -> str:
    """pi-mcp-adapter v2.4.0 types.ts getServerPrefix/formatToolName; any unknown mode means "server"."""
    if tool_prefix == "none":
        return tool
    prefix = server.removesuffix("mcp").rstrip("-") if tool_prefix == "short" else server
    return f"{prefix.replace('-', '_') or 'mcp'}_{tool}"


def test_pi_allows_the_submit_tool_under_the_name_the_adapter_registers_it():
    """Live pi coders looped 50 turns twice: once --tools left out the adapter's prefixed name, once the
    prompt named the bare tool while pi offered only the prefixed one. The staged settings and the
    allow-list must agree on one name, and it must be the contract's own."""
    import json
    from factory.agents.backends.pi import _mcp_json
    from factory.engines.submit_staging import SUBMIT_SERVER_NAME

    prefix = json.loads(_mcp_json({}))["settings"]["toolPrefix"]
    registered = _adapter_registered_name("submit_x", SUBMIT_SERVER_NAME, prefix)
    plan = _plan("pi", PI_TOOLCHAIN)
    assert registered == "submit_x" and registered in plan.args[plan.args.index("--tools") + 1].split(",")


def test_every_engine_tells_the_runner_where_the_submitted_report_lands():
    """A live pi coder's accepted report sat at .pi-output/coder.json while the runner parsed its prose."""
    for engine, toolchain in (("pi", PI_TOOLCHAIN), ("cli", CLI_TOOLCHAIN)):
        plan = _plan(engine, toolchain)
        assert plan.env.get(OUTPUT_FILE_ENV), engine



def test_pi_offers_the_mcp_gateway_only_to_a_run_that_attaches_mcp_servers():
    """Tier 2: pi offered the gateway, a tool no contract named, to every agent."""
    def allowed(**changes):
        args = _plan("pi", PI_TOOLCHAIN, **changes).args
        return args[args.index("--tools") + 1].split(",")
    assert "mcp" not in allowed()
    assert allowed(uses_run_mcp_servers=True)[-2:] == ["mcp", "submit_x"]


def test_pi_stages_the_adapter_proxy_only_for_a_run_that_attaches_its_own_mcp_servers():
    """Tier 2: the adapter registered its proxy tool, which `--tools` does not gate, for every agent."""
    import json
    from factory.agents.backends.pi import _mcp_json
    from factory.engines.submit_staging import SUBMIT_SERVER_NAME

    def proxy_disabled(servers):
        return json.loads(_mcp_json(servers))["settings"]["disableProxyTool"]
    assert proxy_disabled({SUBMIT_SERVER_NAME: {}}) is True
    assert proxy_disabled({SUBMIT_SERVER_NAME: {}, "fs": {}}) is False
