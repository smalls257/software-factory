"""Declarative pipeline graph model.

A PipelineGraph defines nodes, edges, and conditions for a factory blueprint.
The same model drives Temporal execution, local CLI runs, and frontend
visualization. Validated at import time — malformed graphs prevent startup.
"""

from __future__ import annotations

import logging
from collections import deque
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from factory.gate_policy import GatePolicy


logger = logging.getLogger(__name__)

NodeType = Literal["work", "decision", "gate", "terminal"]
EdgeStyle = Literal["default", "retry", "feedback", "escalation"]


class NodeDef(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    type: NodeType
    label: str = ""
    metadata: dict[str, Any] = {}
    # PH4 finding #9: declared safety posture for the gate runner. None means
    # "use the default" — resolve_gate_policy() maps a type=="gate" node with no
    # explicit policy to fail_closed, everything else to fail_open.
    gate_policy: GatePolicy | None = None

    @model_validator(mode="after")
    def _default_label(self) -> "NodeDef":
        if not self.label:
            object.__setattr__(self, "label", self.id)
        return self

    @field_validator("id", mode="after")
    @classmethod
    def _non_empty_id(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Node 'id' must not be empty")
        return v


class EdgeDef(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    source: str
    target: str
    condition: str | None = None
    style: EdgeStyle = "default"
    resolve: Callable[[dict], bool] = Field(default=lambda _: True, exclude=True)

    @field_validator("source", "target", mode="after")
    @classmethod
    def _non_empty_endpoints(cls, v: str) -> str:
        if v != "END" and not v.strip():
            raise ValueError("Edge source/target must not be empty")
        return v

    @field_validator("resolve", mode="before")
    @classmethod
    def _default_resolve(cls, v):
        return v if v is not None else (lambda _: True)


class PipelineGraph(BaseModel):
    model_config = ConfigDict(frozen=True)

    entry: str
    nodes: list[NodeDef]
    edges: list[EdgeDef]

    @model_validator(mode="after")
    def _validate_graph(self) -> "PipelineGraph":
        node_ids = {n.id for n in self.nodes}
        self._check_no_duplicate_ids(node_ids)
        self._check_entry_exists(node_ids)
        self._check_edge_references(node_ids)
        self._check_outbound_edges(node_ids)
        self._check_reachability(node_ids)
        return self

    def _check_no_duplicate_ids(self, node_ids: set[str]) -> None:
        if len(node_ids) == len(self.nodes):
            return
        seen: set[str] = set()
        for n in self.nodes:
            if n.id in seen:
                raise ValueError(f"Duplicate node id: '{n.id}'")
            seen.add(n.id)

    def _check_entry_exists(self, node_ids: set[str]) -> None:
        if self.entry not in node_ids:
            raise ValueError(f"Entry node '{self.entry}' is not a declared node")

    def _check_edge_references(self, node_ids: set[str]) -> None:
        for edge in self.edges:
            if edge.source not in node_ids:
                raise ValueError(f"Edge source '{edge.source}' is not a declared node")
            if edge.target != "END" and edge.target not in node_ids:
                raise ValueError(f"Edge target '{edge.target}' is not a declared node")

    def _check_outbound_edges(self, node_ids: set[str]) -> None:
        terminal_ids = {n.id for n in self.nodes if n.type == "terminal"}
        for node in self.nodes:
            if node.id not in terminal_ids:
                outbound = [e for e in self.edges if e.source == node.id]
                if not outbound:
                    raise ValueError(
                        f"Node '{node.id}' has no outbound edges and is not terminal"
                    )

    def _check_reachability(self, node_ids: set[str]) -> None:
        reachable = self._reachable_from_entry()
        orphans = node_ids - reachable
        if orphans:
            raise ValueError(f"Nodes unreachable from entry: {orphans}")

    def _reachable_from_entry(self) -> set[str]:
        visited: set[str] = set()
        queue: deque[str] = deque([self.entry])
        targets_by_source: dict[str, list[str]] = {}
        for edge in self.edges:
            targets_by_source.setdefault(edge.source, []).append(edge.target)
        while queue:
            node = queue.popleft()
            if node in visited or node == "END":
                continue
            visited.add(node)
            queue.extend(targets_by_source.get(node, []))
        return visited

    def resolve_next(self, current: str, state: dict) -> str:
        """Evaluate outbound edges from current node. Return target of first match.

        Returns "END" if the matched edge targets END.
        Raises RuntimeError if no edge matches (graph bug).
        Raises KeyError if current is not a declared node.
        """
        node_ids = {n.id for n in self.nodes}
        if current not in node_ids:
            raise KeyError(f"Node '{current}' is not in the graph")
        if state.get("gate_infra_failure"):
            infra_route = self._infra_escalation(current, state["gate_infra_failure"])
            if infra_route is not None:
                return infra_route

        outbound = [e for e in self.edges if e.source == current]
        for edge in outbound:
            if edge.resolve(state):
                logger.info(
                    "graph_transition: %s -> %s (%s)",
                    current, edge.target, edge.condition or "unconditional",
                )
                return edge.target

        raise RuntimeError(
            f"No outbound edge resolved for node '{current}'. "
            f"Edges checked: {[e.condition or '(unconditional)' for e in outbound]}. "
            f"This is a graph definition bug."
        )

    def _infra_escalation(self, current: str, cause: str) -> str | None:
        """Platform route for a gate whose tooling was unavailable.

        Ahead of the declared edges because those are shaped for verdicts: a
        gate's "failed" edge feeds the coder, which cannot install a missing
        analyser. Every graph gets this route without declaring it. The
        escalation terminal itself (already reached) returns None so it is
        never rerouted to itself; a graph with no escalation terminal fails
        the run with the cause rather than falling back to the verdict edges.
        """
        terminals = self._escalation_terminals()
        if current in terminals:
            return None
        if len(terminals) != 1:
            raise RuntimeError(
                f"Gate infra failure at '{current}' ({cause}) has no single escalation "
                f"terminal to route to (found {sorted(terminals)})."
            )
        target = next(iter(terminals))
        logger.warning(
            "graph_transition: infra escalation",
            extra={"from_node": current, "to_node": target, "cause": cause},
        )
        return target

    def _escalation_terminals(self) -> set[str]:
        terminal_ids = {n.id for n in self.nodes if n.type == "terminal"}
        return {e.target for e in self.edges if e.style == "escalation" and e.target in terminal_ids}
