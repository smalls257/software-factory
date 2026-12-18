import json
import re

from build_kit import build, check, main
from kit_build.locks import check_locks


def coder_version(kit) -> int:
    """The version the kit declares today, so a bump of the coder prompt does not break these tests."""
    return int(re.search(r"^version: (\d+)$", (kit / "agents-src" / "coder.md").read_text(), re.M).group(1))


def coder_lock_versions(kit) -> list[str]:
    return sorted(json.loads((kit / ".locks/agent/coder.json").read_text()), key=int)


def bump_coder(kit, version=None, word=None):
    path = kit / "agents-src" / "coder.md"
    text = path.read_text()
    if word:
        text = text.replace("learn them", word)
    if version:
        text = text.replace(f"version: {coder_version(kit)}", f"version: {version}")
    path.write_text(text)


def test_first_build_records_a_lock_and_check_passes(kit_copy):
    (kit_copy / ".locks" / "agent" / "coder.json").unlink()
    assert check(kit_copy) != []
    build(kit_copy)
    assert coder_lock_versions(kit_copy) == [str(coder_version(kit_copy))]
    assert check(kit_copy) == []


def test_changing_a_prompt_without_a_bump_fails_check(kit_copy, capsys):
    bump_coder(kit_copy, word="study them")
    assert main(["--check", "--kit-dir", str(kit_copy)]) == 1
    assert "changed without a version bump" in capsys.readouterr().err


def test_building_a_changed_prompt_without_a_bump_refuses(kit_copy, capsys):
    bump_coder(kit_copy, word="study them")
    assert main(["--kit-dir", str(kit_copy)]) == 1
    assert "changed without a version bump" in capsys.readouterr().err


def test_bumping_the_version_passes_and_keeps_the_old_lock_entry(kit_copy):
    before = coder_lock_versions(kit_copy)
    bumped = coder_version(kit_copy) + 1
    bump_coder(kit_copy, version=bumped, word="study them")
    assert main(["--kit-dir", str(kit_copy)]) == 0
    assert main(["--check", "--kit-dir", str(kit_copy)]) == 0
    assert coder_lock_versions(kit_copy) == [*before, str(bumped)]


def test_hand_edited_built_file_is_reported(kit_copy):
    path = kit_copy / "agents" / "coder.json"
    built = json.loads(path.read_text())
    built["model_binding"] = "x"
    path.write_text(json.dumps(built, indent=2, sort_keys=True) + "\n")
    assert check(kit_copy) != []
    assert any("changed without a version bump" in p for p in check_locks(kit_copy))
