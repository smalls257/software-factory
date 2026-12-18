import pytest

from src import library_boot
from src.starter_kit import KitSyncReport, StarterKitMissing

from .starter_kit.kit_fixtures import FakeAgentRepo, FakeNamedRepo, FakeRegistry, loop_payload, write_kit, write_loop


def _repos():
    return {"skill_repo": FakeNamedRepo(), "prompt_repo": FakeNamedRepo(), "agent_def_repo": FakeAgentRepo(),
            "loop_repo": FakeRegistry()}


def _seeding(monkeypatch, outcomes):
    async def fake_seed(pool, manifests):
        return {m["name"]: outcomes.get(m["name"], "unchanged") for m in manifests}
    monkeypatch.setattr(library_boot, "seed_declared_actions", fake_seed)


async def _boot(tmp_path, env=None, repos=None):
    env = env or {"FACTORY_STARTER_KIT_DIR": str(tmp_path)}
    return await library_boot.boot_library(None, env, **(repos or _repos()))


def _first_action_name():
    return library_boot.load_action_manifests()[0]["name"]


async def test_all_unchanged_and_kit_ok_is_ok(tmp_path, monkeypatch):
    _seeding(monkeypatch, {})
    status = await _boot(write_kit(tmp_path))
    assert status.status == "ok" and status.kit.status == "ok"
    assert set(status.actions.values()) == {"unchanged"}


async def test_one_conflict_is_degraded_and_named(tmp_path, monkeypatch):
    name = _first_action_name()
    _seeding(monkeypatch, {name: "conflict"})
    status = await _boot(write_kit(tmp_path))
    assert status.status == "degraded"
    assert status.to_dict()["conflicts"] == [name]


async def test_ahead_is_not_degraded_but_is_visible(tmp_path, monkeypatch):
    name = _first_action_name()
    _seeding(monkeypatch, {name: "ahead"})
    status = await _boot(write_kit(tmp_path))
    assert status.status == "ok"
    assert status.to_dict()["ahead"] == [name]


async def test_degraded_kit_degrades_the_library(tmp_path, monkeypatch):
    _seeding(monkeypatch, {})
    status = await _boot(write_kit(tmp_path, requires_actions={"no_such_action": 1}))
    assert status.kit.status == "degraded" and status.status == "degraded"


async def test_disabled_kit_is_disabled(tmp_path, monkeypatch):
    _seeding(monkeypatch, {})
    status = await _boot(tmp_path, env={"FACTORY_STARTER_KIT": "disabled"})
    assert status.status == "disabled"


async def test_disabled_kit_with_conflict_is_still_degraded(tmp_path, monkeypatch):
    _seeding(monkeypatch, {_first_action_name(): "conflict"})
    status = await _boot(tmp_path, env={"FACTORY_STARTER_KIT": "disabled"})
    assert status.status == "degraded"


async def test_missing_required_kit_stops_the_boot(tmp_path, monkeypatch):
    _seeding(monkeypatch, {})
    with pytest.raises(StarterKitMissing):
        await _boot(tmp_path / "absent")


async def test_observer_loop_keeps_execution_mode_through_boot(tmp_path, monkeypatch):
    _seeding(monkeypatch, {})
    repos = _repos()
    kit = write_kit(tmp_path)
    write_loop(kit, loop_payload("watcher", observer=True))
    await _boot(kit, repos=repos)
    watcher = next(loop for loop in repos["loop_repo"].received if loop["name"] == "watcher")
    assert watcher["graph"]["execution_mode"] == "observer"


def test_to_dict_carries_the_kit_report():
    status = library_boot.LibraryStatus("ok", {}, KitSyncReport(status="ok", kit_name="k"))
    assert status.to_dict()["kit"]["kit_name"] == "k"
