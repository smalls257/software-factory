"""Verify the sandbox entrypoint uses a partial clone so history + diff work
without the full blob download."""
from pathlib import Path


def test_entrypoint_uses_partial_clone():
    entrypoint = Path(__file__).resolve().parents[1] / "docker" / "entrypoint.sh"
    content = entrypoint.read_text()
    assert "--filter=blob:none" in content, "entrypoint must use partial clone"
    assert "--depth=1" not in content, (
        "entrypoint must not shallow-clone; reviewer needs history for diff"
    )


def test_entrypoint_honors_clone_filter_env_override():
    entrypoint = Path(__file__).resolve().parents[1] / "docker" / "entrypoint.sh"
    content = entrypoint.read_text()
    assert "FACTORY_CLONE_FILTER" in content, (
        "entrypoint must honor FACTORY_CLONE_FILTER env override"
    )
