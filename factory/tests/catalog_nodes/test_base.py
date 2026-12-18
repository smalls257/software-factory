from __future__ import annotations

import pytest

from factory.catalog_nodes._base import CatalogNode, SecretReq


def test_secret_req_defaults_to_env_scope():
    s = SecretReq(name="API_KEY")
    assert s.name == "API_KEY"
    assert s.scope_kind == "env"
    assert s.description is None


def test_secret_req_rejects_unknown_scope():
    with pytest.raises(ValueError, match="invalid scope_kind"):
        SecretReq(name="X", scope_kind="bogus")  # type: ignore[arg-type]


def test_catalog_node_descriptor_holds_schema_and_writes():
    node = CatalogNode(
        name="probe",
        description="HTTP probe",
        input_schema={"type": "object", "properties": {"url": {"type": "string"}}},
        output_schema={"type": "object", "properties": {"healthy": {"type": "boolean"}}},
        declared_writes=["healthy"],
        timeout_seconds=30,
    )
    assert node.name == "probe"
    assert node.declared_writes == ["healthy"]
    assert node.timeout_seconds == 30
