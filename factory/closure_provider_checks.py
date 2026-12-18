"""Questions asked of a pinned Loop closure's agents: which hosts their providers need.

Prevents a Distributed Monolith: the egress list is read from the same pins the dispatch later
reads. Whether the sandbox can run those agents is `engines/support_check.py`'s question.
"""

from __future__ import annotations

from factory.agent_workspace._envelope import provider_egress_host
from factory.engines.selection import engine_for_node, node_config_of_closure_node  # noqa: F401
from factory.result import Err, Ok


def closure_agent_nodes(closure: dict) -> list[dict]:
    """Every agent node in the closure, nested loops included."""
    agents: list[dict] = []
    for node in closure.get("nodes") or []:
        if node.get("kind") == "agent":
            agents.append(node)
        elif isinstance(node.get("closure"), dict):
            agents.extend(closure_agent_nodes(node["closure"]))
    return agents


def closure_egress_hosts(closure: dict) -> list[str]:
    """Union of the provider hosts of every pinned agent provider, sorted."""
    hosts: set[str] = set()
    for node in closure_agent_nodes(closure):
        provider = (node.get("config") or {}).get("resolved_provider") or {}
        for urls in ({"PI_BASE_URL": provider.get("base_url")}, provider.get("env_vars") or {}, _engine_block_env(node)):
            if host := provider_egress_host(urls):
                hosts.add(host)
    return sorted(hosts)


def _engine_block_env(node: dict) -> dict[str, str]:
    """The chosen engine's own variables: its base URL host must be reachable too (design R10)."""
    config = node_config_of_closure_node(node)
    match engine_for_node(config):
        case Ok(engine):
            block = ((config["resolved_provider"] or {}).get("engines") or {}).get(engine) or {}
            return block.get("env_vars") or {}
        case Err():
            # Not a swallowed failure: `require_run_supported` refuses a bad or missing stamp before any
            # allow-list is built, so this branch only keeps the helper total.
            return {}
