"""Puts the run's `stack` setting into state so a loop can route on it, or stops with the known stacks."""

from __future__ import annotations

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl
from factory.stacks._shared.canonical_stacks import canonical_stacks
from factory.state import FactoryState

CATALOG_NODE = CatalogNode(
    name="confirm_stack",
    description=(
        "Checks that the run names a known language stack and records it for the steps that follow. "
        "Use when one loop serves several stacks and must pick the right check. "
        "Do not use to detect a stack from the files; it only confirms the run's setting."
    ),
    input_schema={"type": "object", "properties": {"stack": {"type": "string"}}},
    output_schema={"type": "object", "properties": {"stack": {"type": "string"}}},
    declared_writes=["stack", "error"],
    timeout_seconds=10,
)

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Confirm the stack", reads=(), tags=("routing",), secrets=[],
)


def _problem(stack: str) -> str | None:
    known = ", ".join(canonical_stacks())
    if not stack or stack.startswith("${"):
        return f"confirm_stack: no stack was set for this run. Known stacks: {known}"
    if stack not in canonical_stacks():
        return f"confirm_stack: unknown stack {stack!r}. Known stacks: {known}"
    return None


class ConfirmStack(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        params = (state.lifecycle_context or {}).get("params") or {}
        stack = str(params.get("stack") or "").strip()
        problem = _problem(stack)
        return state.model_copy(update={"error": problem} if problem else {"stack": stack})


NODE_IMPL = ConfirmStack()
