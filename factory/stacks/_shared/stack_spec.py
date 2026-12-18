"""The four facts a stack declares about itself, independent of any pipeline.

A stack owns exactly four facts nobody else can infer: its blueprint-facing
name, the runtime label the sandbox sees, the toolchain image it builds in, and
the catalog gate node that validates it. They live here, free of the blueprint
registry, so the stack vocabulary survives the registry's removal.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StackSpec:
    name: str            # Identity the pipeline is published under (snake_case)
    stack_label: str     # Runtime stack the sandbox resolves: "dotnet", "go", ...
    sandbox_image: str = ""  # Blank: runnable directly, no image built (go, generic)
    gate_node: str = ""      # Catalog node id validating this stack, e.g. "check_dotnet"
    loop_ref: str = ""       # Optional default Loop ref ("name@version") for tasks on this stack
