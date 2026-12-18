from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from factory_sdk.result import Err, Ok, Result


def _exec_user_module(file_path: str, *, registry_name: str) -> ModuleType:
    """Load `file_path` as a throwaway module and return it, executed.

    `registry_name` is the `sys.modules` key — distinct per caller so two
    publish attempts against the same file don't collide on a shared module
    identity.
    """
    path = Path(file_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    spec = importlib.util.spec_from_file_location(registry_name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module from {path}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[registry_name] = module
    spec.loader.exec_module(module)
    return module


def load_loop(file_path: str) -> Result[dict, str]:
    """Load a `@loop`-decorated function's definition dict from `file_path`.

    A file with no `@loop` is Err, not an exception: an author pointing the
    CLI at the wrong file made an ordinary mistake, and the message names it.
    A missing file, an import failure, or a DSL validation `ValueError` raised
    while the module executes still propagate — those are not "no loop here".
    """
    module = _exec_user_module(file_path, registry_name="_user_loop")
    for attr in dir(module):
        candidate = getattr(module, attr)
        if callable(candidate) and hasattr(candidate, "_loop_def"):
            return Ok(candidate._loop_def.to_dict())
    return Err(f"No @loop-decorated function found in {file_path}")
