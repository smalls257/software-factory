"""Dispatch a contract to the launch module of the engine it will run on (design 4.5).

Violation prevented: Distributed Monolith. Callers ask `launch_plan(contract, engine, toolchain)`
and never branch on the engine; a new engine is a new entry in the table below. An agent that
declares the engines it supports is refused on any other, before a plan is built (Silent Fallback).
"""

from __future__ import annotations

from types import ModuleType

from factory.engines import cli_launch, pi_launch
from factory.engines.types import AgentContract, EngineName, EngineToolchain, LaunchPlan
from factory.result import Err, Result

_LAUNCH_MODULES: dict[EngineName, ModuleType] = {"pi": pi_launch, "cli": cli_launch}


def launch_plan(contract: AgentContract, engine: EngineName, toolchain: EngineToolchain) -> Result[LaunchPlan]:
    """The launch plan of `contract` on `engine`, or an Err naming what that engine cannot honor."""
    module = _LAUNCH_MODULES.get(engine)
    if module is None:
        return Err(f"no launch module for engine {engine!r}; known engines are {sorted(_LAUNCH_MODULES)}")
    if contract.engines is not None and engine not in contract.engines:
        return Err(f"agent {contract.name!r} supports engines {list(contract.engines)}, not {engine!r}")
    return module.plan(contract, toolchain)
