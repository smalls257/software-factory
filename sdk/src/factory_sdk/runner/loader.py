"""Dotted-path loader for user-authored node functions.

Resolves `_user_nodes.classify` (inline source) or `factory.nodes.coder` (catalog
source) to a callable. Has no domain knowledge — it is a `getattr` after an
`importlib.import_module`.
"""

from __future__ import annotations

import importlib
from typing import Any, Callable, cast


def load_node_function(function_ref: str) -> Callable[..., Any]:
    if "." not in function_ref:
        raise ValueError(
            f"Invalid function_ref '{function_ref}': expected 'module.path.function_name'"
        )
    parts = function_ref.split(".")
    first_import_err: ModuleNotFoundError | None = None
    for split in range(len(parts) - 1, 0, -1):
        module_path = ".".join(parts[:split])
        try:
            obj: Any = importlib.import_module(module_path)
        except ModuleNotFoundError as exc:
            if first_import_err is None:
                first_import_err = exc
            continue
        if first_import_err is not None and not hasattr(obj, parts[split]):
            raise first_import_err
        for attr in parts[split:]:
            obj = getattr(obj, attr)
        return cast(Callable[..., Any], obj)
    raise first_import_err or ModuleNotFoundError(function_ref)
