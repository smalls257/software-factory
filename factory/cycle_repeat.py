"""How often a nested loop repeats, and when it may stop early."""

from __future__ import annotations

from factory.condition_evaluator import evaluate_condition
from factory.state import FactoryState


def max_cycles_of(repeat_config: dict | None) -> int:
    if not isinstance(repeat_config, dict) or repeat_config.get("max_cycles") is None:
        return 1
    raw = repeat_config["max_cycles"]
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise ValueError(f"Nested loop max_cycles must be a positive integer; got {raw!r}")
    return raw


def has_converged(convergence: dict | None, state: FactoryState, history: list[float]) -> bool:
    if not isinstance(convergence, dict) or not convergence:
        return False
    if "metric" in convergence:
        val = state.get(convergence["metric"]) if convergence["metric"] in FactoryState.model_fields else None
        if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
            return False
        history.append(float(val))
        window = int(convergence.get("window", 1))
        return len(history) >= window and all(v < float(convergence["threshold"]) for v in history[-window:])
    return bool(evaluate_condition(convergence, state.model_dump()))
