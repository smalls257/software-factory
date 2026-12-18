"""Real-shaped C4 `resolved_provider` records and closures for provider-binding tests."""

LOCAL_PROVIDER = {
    "id": "local-llama",
    "display_name": "Local Llama",
    "agent_provider": "compat_chat",
    "base_url": "http://llama.lan:8081/v1",
    "env_vars": {"PI_BASE_URL": "http://llama.lan:8081/v1", "OPENAI_API_KEY": "local"},
    "available_models": [{"id": "m-local", "context_window": 262144}],
    "engines": {"pi": {"env_vars": {}, "provider_family": "compat_chat"}},
}
CLI_PROVIDER = {
    "id": "cli-engine",
    "display_name": "CLI Engine",
    "agent_provider": "cli_family",
    "base_url": None,
    "env_vars": {},
    "available_models": [{"id": "m-cli", "context_window": 200000}],
    "engines": {"cli": {"env_vars": {}, "bin": "cli-stub-bin"}},
}
SECOND_LOCAL_PROVIDER = {
    **LOCAL_PROVIDER,
    "id": "other-llama",
    "base_url": "http://other.lan:9000/v1",
    "env_vars": {"PI_BASE_URL": "http://other.lan:9000/v1", "OPENAI_API_KEY": "local"},
}


def stamp_of(provider: dict | None) -> dict | None:
    """The engine stamp a pin cut now would carry: the provider's single served engine."""
    engines = (provider or {}).get("engines") or {}
    return {"name": next(iter(engines))} if len(engines) == 1 else None


def agent_node(name: str, provider: dict | None, model: str) -> dict:
    config = {"model_binding": {"provider_id": provider["id"] if provider else None, "model": model}}
    if provider is not None:
        config["resolved_provider"] = provider
        config["resolved_engine"] = stamp_of(provider)
    return {"id": name, "kind": "agent", "name": name, "config": config}


def node_config(name: str, provider: dict | None, model: str) -> dict:
    """The dict execute_node hands to the generic runner (node_config_from_closure's shape)."""
    return {
        "node_name": name, "node_type": "agent", "model": model,
        "provider_id": provider["id"] if provider else None, "provider_env": {},
        "resolved_provider": provider,
        "resolved_engine": stamp_of(provider),
    }


def loop_node(name: str, children: list[dict]) -> dict:
    sub_closure = {"entry_node": children[0]["name"], "nodes": children, "edges": []}
    return {"id": name, "kind": "loop", "name": name, "version": 1, "config": {}, "closure": sub_closure}


def closure_of(nodes: list[dict], sandbox_mode: str | None = None) -> dict:
    closure = {"entry_node": nodes[0]["name"], "nodes": nodes, "edges": []}
    if sandbox_mode:
        closure["sandbox_mode"] = sandbox_mode
    return closure
