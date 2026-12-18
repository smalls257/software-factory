import pytest

from src.starter_kit import KitSettings, StarterKitMissing, sync_starter_kit

from .kit_fixtures import FakeAgentRepo, FakeNamedRepo, FakeRegistry, loop_payload, write_kit, write_loop


def _repos(**fail_on):
    return {"skill_repo": FakeNamedRepo(), "prompt_repo": FakeNamedRepo(), "agent_def_repo": FakeAgentRepo(),
            "loop_repo": FakeRegistry(fail_on.get("loops"))}


async def _sync(directory, mode="required", declared=None, repos=None):
    repos = repos or _repos()
    report = await sync_starter_kit(KitSettings(mode, directory), declared_actions=declared or {}, **repos)
    return report, repos


async def test_valid_kit_publishes_everything_children_first(tmp_path):
    report, repos = await _sync(write_kit(tmp_path))
    assert report.status == "ok" and report.problems == []
    assert report.counts == {"skills": 1, "prompts": 1, "agents": 2, "loops": 2}
    assert repos["loop_repo"].names() == ["child", "parent"]
    assert [loop["version"] for loop in repos["loop_repo"].received] == [1, 1]
    assert repos["loop_repo"].received[0]["graph"]["execution_mode"] == "observer"
    assert report.content_hash and report.kit_name == "fixture-kit"


async def test_empty_folder_when_required_raises_with_remedy(tmp_path):
    with pytest.raises(StarterKitMissing, match="FACTORY_STARTER_KIT=disabled") as caught:
        await _sync(tmp_path)
    assert str(tmp_path) in str(caught.value)


async def test_missing_folder_when_required_raises(tmp_path):
    with pytest.raises(StarterKitMissing):
        await _sync(tmp_path / "absent")


async def test_empty_folder_when_disabled_reports_disabled_and_touches_nothing(tmp_path):
    report, repos = await _sync(tmp_path, mode="disabled")
    assert report.status == "disabled"
    assert repos["loop_repo"].received == [] and repos["agent_def_repo"].upserts == []
    assert repos["skill_repo"].upserts == [] and repos["prompt_repo"].upserts == []


async def test_unmet_action_version_degrades_and_publishes_no_loop(tmp_path):
    kit = write_kit(tmp_path, requires_actions={"open_pull_request": 2})
    report, repos = await _sync(kit, declared={"open_pull_request": 1})
    assert report.status == "degraded"
    assert any("open_pull_request@2" in problem for problem in report.problems)
    assert repos["loop_repo"].received == []


async def test_agent_edited_after_lock_is_skipped_others_publish(tmp_path):
    kit = write_kit(tmp_path)
    (kit / "agents" / "coder.json").write_text('{"name": "coder", "version": 1, "description": "edited"}\n')
    report, repos = await _sync(kit)
    assert report.status == "degraded"
    assert any("agent coder@1" in problem for problem in report.problems)
    assert repos["agent_def_repo"].names() == ["reviewer"]


async def test_examples_folder_is_never_published(tmp_path):
    _, repos = await _sync(write_kit(tmp_path))
    assert "never_synced" not in repos["loop_repo"].names()


async def test_one_failing_loop_is_reported_and_the_rest_continue(tmp_path):
    kit = write_kit(tmp_path)
    write_loop(kit, loop_payload("solo"))
    repos = _repos(loops={"child": RuntimeError("version conflict")})
    report, _ = await _sync(kit, repos=repos)
    assert report.status == "degraded"
    assert any("loop child" in problem and "version conflict" in problem for problem in report.problems)
    assert "solo" in repos["loop_repo"].names()


async def test_loop_cycle_publishes_no_loop_and_is_reported(tmp_path):
    kit = write_kit(tmp_path)
    write_loop(kit, loop_payload("child", children=["parent"]))
    report, repos = await _sync(kit)
    assert report.status == "degraded" and repos["loop_repo"].received == []


async def test_file_named_differently_from_its_declared_name_is_skipped_and_reported(tmp_path):
    kit = write_kit(tmp_path)
    (kit / "agents" / "reviewer.json").rename(kit / "agents" / "other.json")
    (kit / ".locks" / "agent" / "reviewer.json").rename(kit / ".locks" / "agent" / "other.json")
    report, repos = await _sync(kit)
    assert report.status == "degraded" and any("other" in p and "reviewer" in p for p in report.problems)
    assert repos["agent_def_repo"].names() == ["coder"]


async def test_corrupt_lock_file_degrades_instead_of_stopping_the_boot(tmp_path):
    kit = write_kit(tmp_path)
    (kit / ".locks" / "agent" / "coder.json").write_text("{not json")
    report, repos = await _sync(kit)
    assert report.status == "degraded" and repos["agent_def_repo"].names() == ["reviewer"]


async def test_unparseable_kit_file_degrades_and_publishes_nothing(tmp_path):
    kit = write_kit(tmp_path)
    (kit / "agents" / "coder.json").write_text("{not json")
    report, repos = await _sync(kit)
    assert report.status == "degraded" and "could not be parsed" in report.problems[0]
    assert repos["loop_repo"].received == [] and repos["skill_repo"].upserts == []


async def test_invalid_kit_json_still_raises(tmp_path):
    kit = write_kit(tmp_path)
    (kit / "kit.json").write_text('{"name": "k"}')
    with pytest.raises(ValueError, match="requires_actions"):
        await _sync(kit)


async def test_parent_loops_are_not_published_when_a_child_fails_or_is_locked_out(tmp_path):
    kit = write_kit(tmp_path)
    write_loop(kit, loop_payload("grandparent", children=["parent"]))
    repos = _repos(loops={"child": RuntimeError("boom")})
    report, _ = await _sync(kit, repos=repos)
    assert repos["loop_repo"].received == []
    assert any("loop parent not published: child loop child" in p for p in report.problems), report.problems
    assert any("loop grandparent not published: child loop parent" in p for p in report.problems)


async def test_edited_child_loop_blocks_its_parent(tmp_path):
    kit = write_kit(tmp_path)
    (kit / "loops" / "child.json").write_text('{"name": "child", "version": 1}\n')
    report, repos = await _sync(kit)
    assert repos["loop_repo"].received == []
    assert any("loop parent not published: child loop child" in p for p in report.problems), report.problems


async def test_agent_conflict_is_reported_with_the_exact_message(tmp_path):
    kit = write_kit(tmp_path)
    repos = _repos()
    repos["agent_def_repo"].rows[("coder", 1)] = {"name": "coder", "version": 1, "description": "operator's own"}
    report, _ = await _sync(kit, repos=repos)
    assert "agent coder@1 already exists with different content" in report.problems
    assert repos["agent_def_repo"].upserts and repos["agent_def_repo"].names() == ["coder", "reviewer"]
