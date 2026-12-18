"""Which compose stack a sandbox container belongs to.

The live stack and the browser-test stack share one Docker daemon. Without an
owner label on every container, each stack's orphan sweep sees the other's runs
as "not in my Redis" and removes them (a Distributed Monolith through the daemon).
"""
from __future__ import annotations

import os

STACK_LABEL = "factory.stack"
STACK_ROLE_ENV = "FACTORY_STACK_ROLE"
DEFAULT_STACK_ROLE = "live"  # same default context-service reports


def current_stack_role() -> str:
    """This process's stack. An empty value counts as unset: compose passes
    `FACTORY_STACK_ROLE=` through as an empty string when the host has none."""
    return os.environ.get(STACK_ROLE_ENV, "").strip() or DEFAULT_STACK_ROLE


def owned_sandbox_filters() -> list[str]:
    """`docker ps` filter args selecting only sandboxes this stack started.

    A container without the owner label (started before this label existed) never
    matches. That is deliberate: its owner is unknowable, and removing a container
    that may belong to the other stack is the failure this module exists to prevent.
    scripts/teardown.sh is what clears such containers.
    """
    return [
        "--filter", "label=factory.sandbox=true",
        "--filter", f"label={STACK_LABEL}={current_stack_role()}",
    ]
