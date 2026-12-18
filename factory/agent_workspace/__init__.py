"""Repo-clone workspace runtime — the older of the two sandbox systems.

Hosts a cloned repository on the host, in a Docker container, or in a GitHub Codespace so an
agent can run shell commands against it (build, test, lint, git ops).
Isolation policy is selected by FACTORY_SANDBOX_MODE; the default
'local' clones to a host tmpdir, 'docker' uses one container per run,
'codespaces' one GitHub Codespace per run.

For the per-run hardened ndjson runtime used by node-function execution,
see `factory.sandbox` instead.
"""

from factory.agent_workspace.dispatcher import (
    CONTAINER_WORKSPACE,
    create_sandbox,
    destroy_sandbox,
    engine_support,
    exec_in_sandbox,
    host_url_for_sandbox,
    interactive_argv,
    open_interactive_process,
    read_sandbox_file,
    resolve_toolchains,
    sweep_orphaned_sandboxes,
    write_sandbox_file,
)

__all__ = [
    "CONTAINER_WORKSPACE",
    "create_sandbox",
    "destroy_sandbox",
    "engine_support",
    "exec_in_sandbox",
    "host_url_for_sandbox",
    "interactive_argv",
    "open_interactive_process",
    "read_sandbox_file",
    "resolve_toolchains",
    "sweep_orphaned_sandboxes",
    "write_sandbox_file",
]
