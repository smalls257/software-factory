"""Node return-shape adapter.

Normalizes `(FactoryState) -> dict | FactoryState` node callables into
`(FactoryState) -> FactoryState` by merging dict patches onto a copy of state.
"""

from __future__ import annotations

from typing import Any, Callable

from factory.state import FactoryState


def adapt_node(fn: Callable[[FactoryState], Any]) -> Callable[[FactoryState], FactoryState]:
    """Wrap a dict-patch or FactoryState node callable to always return FactoryState."""

    def _wrapped(state: FactoryState) -> FactoryState:
        result = fn(state)
        if isinstance(result, FactoryState):
            return result
        if result is None:
            raise TypeError(f"Node {fn.__name__!r} returned None; expected a dict patch or FactoryState.")
        if not result:
            return state
        return state.model_copy(update=result)

    _wrapped.__name__ = getattr(fn, "__name__", "adapted_node")
    _wrapped.__wrapped__ = fn  # type: ignore[attr-defined]
    return _wrapped
