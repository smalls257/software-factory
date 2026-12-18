"""The stack vocabulary, read off the stacks themselves.

Every stack under `factory/stacks/*/stack.py` declares what it is:
`stack_label` names its runtime stack and `sandbox_image` names the container
it builds in (`StackSpec`, stack_spec.py). This module turns those declarations
into the maps the rest of the factory reads.

Two sets, deliberately distinct:

  canonical_stacks()  -- every stack any stack.py DECLARES. The vocabulary.
  stack_images()      -- only those with an image built. The provisionable set.

`go` and `generic` sit in the first and not the second: real stacks with no
image built (operator decision, tracker #66). Keeping them apart lets
`_missing_image_error` tell an operator "this stack exists but has no image"
rather than "no such stack".
"""

from __future__ import annotations

import importlib
import pkgutil
from functools import lru_cache
from typing import Iterable

import factory.stacks as _stacks_pkg
from factory.stacks._shared.stack_spec import StackSpec


def canonical_stacks() -> tuple[str, ...]:
    """Every stack label declared by a discovered stack, sorted."""
    return _declared_stacks(_discovered_specs())


def stack_images() -> dict[str, str]:
    """Canonical stack -> sandbox container image, for stacks with one built."""
    return _stack_images(_discovered_specs())


def _declared_stacks(metas: Iterable[StackSpec]) -> tuple[str, ...]:
    return tuple(sorted({m.stack_label for m in metas if m.stack_label}))


def _stack_images(metas: Iterable[StackSpec]) -> dict[str, str]:
    images: dict[str, str] = {}
    for meta in metas:
        if not meta.sandbox_image:
            continue
        if not meta.stack_label:
            raise ValueError(_orphan_image_error(meta))
        claimed = images.get(meta.stack_label)
        if claimed is not None and claimed != meta.sandbox_image:
            raise ValueError(_conflicting_image_error(meta, claimed))
        images[meta.stack_label] = meta.sandbox_image
    return images


@lru_cache(maxsize=1)
def _discovered_specs() -> tuple[StackSpec, ...]:
    """Discovery imports every stack module, so it is cached."""
    names = (m.name for m in pkgutil.iter_modules(_stacks_pkg.__path__) if m.ispkg)
    declaring = (n for n in names if not n.startswith("_"))
    return tuple(sorted((_load_spec(n) for n in declaring), key=lambda s: s.name))


def _load_spec(stack_dir: str) -> StackSpec:
    """A stack package with no stack.py is a defect, not an empty vocabulary."""
    return importlib.import_module(f"factory.stacks.{stack_dir}.stack").SPEC


def _orphan_image_error(meta: StackSpec) -> str:
    return (
        f"Stack '{meta.name}' declares sandbox_image "
        f"'{meta.sandbox_image}' but no stack_label. The image map is keyed on "
        f"the runtime stack, so there is no key to file it under and the stack "
        f"would silently read as unprovisionable. Set stack_label in that "
        f"stack's stack.py."
    )


def _conflicting_image_error(meta: StackSpec, claimed: str) -> str:
    return (
        f"Stack '{meta.stack_label}' is claimed by two different sandbox "
        f"images: '{claimed}' and '{meta.sandbox_image}' (the latter from "
        f"stack '{meta.name}'). One stack means one toolchain -- resolving "
        f"this by last-write-wins would make the winner depend on directory "
        f"sort order. Give them distinct stack_labels, or agree on one image."
    )
