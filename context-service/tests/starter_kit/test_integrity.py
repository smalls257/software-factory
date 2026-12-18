from src.starter_kit import verify_kit_locks
from src.starter_kit.integrity import kit_content_hash

from .kit_fixtures import lock_file, write_kit, write_prompt, write_skill


def test_untouched_kit_has_no_lock_problems(tmp_path):
    assert verify_kit_locks(write_kit(tmp_path)) == []


def test_edited_agent_reports_change_without_version_bump(tmp_path):
    kit = write_kit(tmp_path)
    (kit / "agents" / "coder.json").write_text('{"name": "coder", "version": 1}\n')
    assert verify_kit_locks(kit) == ["agent coder@1 changed without a version bump"]


def test_missing_lock_file_is_a_problem(tmp_path):
    kit = write_kit(tmp_path)
    (kit / ".locks" / "loop" / "child.json").unlink()
    assert verify_kit_locks(kit) == ["loop child: no lock recorded"]


def test_content_hash_moves_with_content_and_ignores_examples(tmp_path):
    kit = write_kit(tmp_path)
    before = kit_content_hash(kit)
    (kit / "examples" / "loops" / "never_synced.json").write_text("{}")
    assert kit_content_hash(kit) == before
    (kit / "prompts" / "greet.md").write_text("changed")
    assert kit_content_hash(kit) != before


def test_corrupt_lock_file_is_a_problem_not_an_exception(tmp_path):
    kit = write_kit(tmp_path)
    (kit / ".locks" / "agent" / "coder.json").write_text("{not json")
    assert any(p.startswith("agent coder:") for p in verify_kit_locks(kit))


def test_skill_lock_is_checked_when_present_and_not_required_when_absent(tmp_path):
    kit = write_kit(tmp_path)
    assert verify_kit_locks(kit) == []
    skill = write_skill(kit, "review", version=1)
    lock_file(kit, "skill", "review", 1, skill)
    assert verify_kit_locks(kit) == []
    skill.write_text("---\nname: review\nversion: 1\n---\nedited\n")
    assert verify_kit_locks(kit) == ["skill review@1 changed without a version bump"]


def test_prompt_with_a_lock_for_another_version_is_a_problem(tmp_path):
    kit = write_kit(tmp_path)
    prompt = write_prompt(kit, "greet", version=1)
    lock_file(kit, "prompt", "greet", 1, prompt)
    write_prompt(kit, "greet", version=2)
    assert verify_kit_locks(kit) == ["prompt greet@2: no lock recorded"]
