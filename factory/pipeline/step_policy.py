"""Pure per-step state/graph plumbing shared by the cycle walker."""

from __future__ import annotations

import logging

from factory.pipeline.graph import PipelineGraph
from factory.state import FactoryState

logger = logging.getLogger(__name__)

# Hard ceiling against infinite loops in the walker.
MAX_PIPELINE_STEPS = 30


def _apply_patch(state: FactoryState, patch: dict) -> FactoryState:
    """Apply a node's partial-state patch, logging any key absent from FactoryState."""
    known = {k: v for k, v in patch.items() if k in FactoryState.model_fields}
    dropped = [k for k in patch if k not in FactoryState.model_fields]
    if dropped:
        logger.warning(
            "_apply_patch dropped non-model-field keys: %s (trace_id=%s task_id=%s)",
            sorted(dropped), getattr(state, "trace_id", None), getattr(state, "task_id", None),
        )
    return state.model_copy(update=known)


def _resolve_edge_context(graph: PipelineGraph, current_node: str, next_node: str) -> tuple[str, str]:
    """Look up edge metadata for a node transition. Returns (condition, style)."""
    for edge in graph.edges:
        if edge.source == current_node and edge.target == next_node:
            return edge.condition or "", edge.style or ""
    return "", ""
