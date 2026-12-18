"""Platform MCP servers: granted by the contract, carried by the plan, offered on both engines.

A live pi review asked for help because `pull_request_reviewer@1`'s prompt names `get_diff` and
`get_log` and, after S14 deleted reviewer.ts, no engine offered them (Paper Tiger).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from factory.agents.backends._cli_env import resolve_tool_and_permission_flags
from factory.agents.backends._pi_config import _mcp_json
from factory.engines import interfaces, platform_servers
from factory.engines.contract import neutral_agent_contract
from factory.engines.submit_staging import SUBMIT_SERVER_NAME
from factory.result import Ok
from factory.tests._engine_toolchains import CLI_TOOLCHAIN, PI_TOOLCHAIN

_LEGACY = Path(__file__).parent / "fixtures" / "engine_contract" / "legacy_agents"
_REVIEW_KEY = platform_servers.server_key(platform_servers.REVIEW_GIT)


def _legacy_contract(name: str):
    definition = json.loads((_LEGACY / f"{name}.json").read_text())
    match neutral_agent_contract({**definition, "node_name": name}):
        case Ok(contract):
            return definition, contract
    pytest.fail(f"{name} did not normalize")


def _plan(contract, engine):
    toolchain = {"pi": PI_TOOLCHAIN, "cli": CLI_TOOLCHAIN}[engine]
    match interfaces.launch_plan(contract, engine, toolchain):
        case Ok(plan):
            return plan
    pytest.fail(f"{contract.name} has no {engine} plan")


def test_every_git_tool_the_reviewer_prompt_names_is_offered_on_both_engines():
    definition, contract = _legacy_contract("pull_request_reviewer")
    named = {tool for tool in ("get_diff", "get_log") if re.search(rf"`{tool}`", definition["prompt"]["system"])}
    assert named == {"get_diff", "get_log"}, "the reviewer prompt no longer names its git tools; update this guard"
    pi = _plan(contract, "pi")
    assert named <= set(pi.args[pi.args.index("--tools") + 1].split(","))
    cli = _plan(contract, "cli")
    flags = resolve_tool_and_permission_flags(cli.env, tools=list(contract.tools))
    assert f"mcp__{_REVIEW_KEY}" in flags[flags.index("--allowedTools") + 1].split(",")
    assert set(platform_servers.tool_names(platform_servers.granted_servers(cli.env))) == named


def test_an_agent_granted_no_platform_server_gets_none():
    _, contract = _legacy_contract("coder")
    assert contract.platform_servers == ()
    assert platform_servers.PLATFORM_SERVERS_ENV not in _plan(contract, "pi").env


def test_a_platform_server_this_worker_lacks_is_refused_loudly():
    with pytest.raises(ValueError, match="does not have"):
        platform_servers.granted_servers({platform_servers.PLATFORM_SERVERS_ENV: "review_git,teleport"})


def test_platform_servers_are_staged_with_the_repo_they_read(tmp_path):
    written = {}
    entries = platform_servers.stage_platform_servers(
        (platform_servers.REVIEW_GIT,), PI_TOOLCHAIN, written.__setitem__, "/workspace/repo")
    entry = entries[_REVIEW_KEY]
    assert entry["args"][0] in written and entry["env"] == {"FACTORY_REVIEW_REPO": "/workspace/repo"}


def test_pi_offers_no_proxy_when_every_server_is_the_platforms_own():
    proxy_off = json.loads(_mcp_json({SUBMIT_SERVER_NAME: {}, _REVIEW_KEY: {}}))["settings"]["disableProxyTool"]
    assert proxy_off is True
