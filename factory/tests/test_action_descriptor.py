import pytest

from factory.action_descriptor import (
    ActionDescriptor, content_hash, describe_catalog_action, function_ref_for, manifest_for,
)
from factory.catalog_nodes._base import CatalogNode, SecretReq


def _descriptor(**overrides) -> ActionDescriptor:
    fields = dict(name="x", version=1, title="X", description="d", node_type="action", entry="NODE_IMPL.run")
    return ActionDescriptor(**{**fields, **overrides})


def test_function_ref_joins_module_and_entry():
    assert function_ref_for("factory.nodes.x", _descriptor()) == "factory.nodes.x.NODE_IMPL.run"


def test_content_hash_ignores_hash_history_and_key_order():
    manifest = manifest_for("factory.nodes.x", _descriptor())
    shuffled = dict(reversed(list(manifest.items())))
    shuffled["history"] = {"1": "anything"}
    shuffled["content_hash"] = "stale"
    assert content_hash(shuffled) == content_hash(manifest) == manifest["content_hash"]


def test_content_hash_changes_with_description():
    first = manifest_for("m", _descriptor())
    second = manifest_for("m", _descriptor(description="other"))
    assert first["content_hash"] != second["content_hash"]


@pytest.mark.parametrize("overrides", [
    {"version": 0}, {"name": ""}, {"title": ""}, {"entry": ""},
])
def test_invalid_descriptor_raises(overrides):
    with pytest.raises(ValueError):
        _descriptor(**overrides)


def test_describe_catalog_action_copies_catalog_facts():
    node = CatalogNode(name="n", description="desc", input_schema={}, output_schema={}, declared_writes=["w"])
    action = describe_catalog_action(node, version=3, title="N", tags=("t",))
    assert (action.name, action.description, action.writes, action.entry) == ("n", "desc", ("w",), "NODE_IMPL.run")


def test_describe_catalog_action_carries_secrets_without_their_docs():
    node = CatalogNode(name="n", description="desc", input_schema={}, output_schema={}, declared_writes=[])
    secret = SecretReq("TOKEN", scope_kind="project", description="docs only", required=False)
    action = describe_catalog_action(node, version=1, title="N", secrets=[secret])
    assert action.required_secrets == ({"name": "TOKEN", "scope_kind": "project", "required": False},)
