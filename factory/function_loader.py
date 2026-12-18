"""Compatibility shim — the canonical loader lives in factory_sdk.runner.loader.

Existing call sites import `factory.function_loader.load_node_function`. This
module re-exports the runner-package loader so the runtime contract has exactly
one implementation.
"""

from factory_sdk.runner.loader import load_node_function

__all__ = ["load_node_function"]
