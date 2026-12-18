from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.models import CatalogNode, GatePolicy, NodeType


def test_catalog_node_serializes_summary_and_source():
    node = CatalogNode(
        name="commit",
        node_type=NodeType.ACTION,
        operation_summary="Commits the working tree",
        source_code="async def commit_node(state): ...",
    )
    data = node.model_dump(mode="json")
    assert data["operation_summary"] == "Commits the working tree"
    assert data["source_code"] == "async def commit_node(state): ..."

    roundtrip = CatalogNode(**data)
    assert roundtrip.operation_summary == "Commits the working tree"


def test_gate_policy_defaults_to_none():
    # None means "not declared" — distinct from any of the three declared
    # policies. A hard-coded default here would collapse that distinction.
    node = CatalogNode(name="gate", node_type=NodeType.GATE)
    assert node.gate_policy is None


def test_gate_policy_accepts_each_declared_value():
    for policy in GatePolicy:
        node = CatalogNode(name="gate", node_type=NodeType.GATE, gate_policy=policy)
        assert node.gate_policy == policy
        assert node.model_dump(mode="json")["gate_policy"] == policy.value


def test_gate_policy_rejects_undeclared_value():
    with pytest.raises(ValidationError):
        CatalogNode(name="gate", node_type=NodeType.GATE, gate_policy="sorta_fail_open")
