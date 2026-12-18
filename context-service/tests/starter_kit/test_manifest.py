import json

import pytest

from src.starter_kit import StarterKitMissing, missing_required_actions, read_kit_manifest


def test_missing_manifest_raises_with_remedy(tmp_path):
    with pytest.raises(StarterKitMissing) as caught:
        read_kit_manifest(tmp_path)
    assert str(tmp_path) in str(caught.value) and "FACTORY_STARTER_KIT=disabled" in str(caught.value)


def test_manifest_missing_a_key_raises_naming_it(tmp_path):
    (tmp_path / "kit.json").write_text(json.dumps({"name": "k", "version": "1"}))
    with pytest.raises(ValueError, match="requires_actions"):
        read_kit_manifest(tmp_path)


def test_manifest_is_returned_when_complete(tmp_path):
    (tmp_path / "kit.json").write_text(json.dumps({"name": "k", "version": "1", "requires_actions": {}}))
    assert read_kit_manifest(tmp_path)["name"] == "k"


def test_absent_and_outdated_actions_are_listed_present_ones_are_not():
    manifest = {"requires_actions": {"open_pull_request": 2, "commit_and_push": 1, "gone": 1}}
    problems = missing_required_actions(manifest, {"open_pull_request": 1, "commit_and_push": 1})
    assert problems == ["gone@1 (platform has none)", "open_pull_request@2 (platform has 1)"]
