import importlib
import json
from pathlib import Path

import pytest

from factory.function_loader import load_node_function

MANIFEST_DIR = Path(__file__).resolve().parents[2] / "context-service" / "src" / "seed_data" / "actions"
MANIFESTS = sorted(MANIFEST_DIR.glob("*.json"))


def test_manifest_folder_is_not_empty():
    assert MANIFESTS, f"no manifests in {MANIFEST_DIR}"


@pytest.mark.parametrize("path", MANIFESTS, ids=lambda p: p.stem)
def test_manifest_function_ref_loads_and_names_match(path):
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert callable(load_node_function(manifest["function_ref"]))
    assert _module_of(manifest["function_ref"]).ACTION.name == manifest["name"]


def _module_of(function_ref: str):
    """Action modules sit directly in factory.nodes or factory.catalog_nodes: three segments."""
    return importlib.import_module(".".join(function_ref.split(".")[:3]))
