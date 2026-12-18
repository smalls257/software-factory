"""Compatibility path for `LoopCycleInput`, which now lives in `factory.cycle_input`.

WHY A RE-EXPORT: external callers and the C# wire docs know this import path. The shape moved
out of the core so the runtime substrate can read it without importing the composition core.
"""
from factory.cycle_input import LoopCycleInput

__all__ = ["LoopCycleInput"]
