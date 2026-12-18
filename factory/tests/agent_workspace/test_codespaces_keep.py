"""Keeping a failed run's Codespace: the expiry marker, the env-file scrub, and the sweep's reading of it."""

from __future__ import annotations

import json
import logging
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from factory.agent_workspace import _codespaces_ready as _ready, codespaces, kept_sandbox
from factory.agent_workspace._codespaces_keep import (
    expired_kept, kept_display_name, kept_until, keep_sandbox,
)
from factory.agent_workspace._codespaces_scrub import scrub_steps
from factory.agent_workspace._codespaces_ssh import REMOTE_ENV_FILE
from factory.engines.selection import ENGINE_ENV_KEYS
from factory.result import Err, Ok
from factory.tests.agent_workspace.test_codespaces import CODESPACE, RUN_ID, GhStub, _done, _Registry

NOW = datetime(2026, 12, 17, 14, 30, 0, 123456, tzinfo=timezone.utc)
EXPIRES = datetime(2026, 12, 18, 14, 30, 0, tzinfo=timezone.utc)
MARKER = "kept-until-20261218T143000Z-0b6f1c1e"


@pytest.fixture
def gh(monkeypatch) -> GhStub:
    stub = GhStub()
    monkeypatch.setattr(subprocess, "run", stub)
    monkeypatch.setattr(_ready.time, "sleep", lambda _s: None)
    return stub


def test_keep_renames_the_codespace_to_the_expiry_marker(gh):
    result = keep_sandbox(CODESPACE, RUN_ID, now=NOW)

    assert gh.of("edit")[0]["argv"] == ["gh", "codespace", "edit", "-c", CODESPACE, "--display-name", MARKER]
    assert result == Ok(kept_sandbox.KeptSandbox(name=CODESPACE, expires_at=EXPIRES))


def test_keep_scrubs_before_handing_over(gh):
    keep_sandbox(CODESPACE, RUN_ID, now=NOW)

    labels = [label for label, _argv in scrub_steps()]
    assert gh.verbs() == ["ssh"] * len(labels) + ["edit"]


def test_the_scrub_stops_run_processes_first_and_removes_the_env_file_last():
    steps = dict(scrub_steps())
    labels = list(steps)

    assert labels[0] == "stop the run's leftover processes"
    assert labels[-1] == f"remove {REMOTE_ENV_FILE}"
    assert steps[labels[-1]] == ["rm", "-f", REMOTE_ENV_FILE]


def test_the_process_scrub_matches_the_env_keys_every_engine_launch_carries():
    kill = dict(scrub_steps())["stop the run's leftover processes"][-1]

    for key in ENGINE_ENV_KEYS:
        assert key in kill
    assert "/proc/" in kill and "kill -KILL" in kill and "environ" in kill


def test_the_file_scrub_removes_what_the_factory_wrote_for_the_engine_and_its_transcripts():
    steps = dict(scrub_steps())
    staged = " ".join(steps["remove staged engine config"])
    transcripts = " ".join(steps["remove engine session transcripts"])

    assert "/tmp/.factory_cli_mcp_*.json" in staged and "/workspace/repo/.pi" in staged and "$HOME/.pi" in staged
    assert "*.jsonl" in transcripts and f"-newer {REMOTE_ENV_FILE}" in transcripts and "-delete" in transcripts


def test_every_scrub_script_is_valid_shell():
    for _label, argv in scrub_steps():
        if argv[:2] == ["bash", "-c"]:
            assert subprocess.run(["bash", "-n", "-c", argv[2]], capture_output=True).returncode == 0


def test_the_staged_mcp_prefix_is_the_one_the_cli_backend_writes():
    from pathlib import Path
    import factory.agents.backends.cli as cli
    assert "/tmp/.factory_cli_mcp_" in Path(cli.__file__).read_text()


def test_keep_does_not_rename_when_any_scrub_step_fails(gh):
    gh.ssh_results = [_done(), _done(rc=1, stderr="find: denied")]

    result = keep_sandbox(CODESPACE, RUN_ID, now=NOW)

    assert isinstance(result, Err) and "find: denied" in result.error
    assert gh.of("edit") == []


def test_keep_reports_a_failed_rename(gh, caplog):
    gh.edit_result = _done(rc=1, stderr="display name taken")
    with caplog.at_level(logging.ERROR):
        result = keep_sandbox(CODESPACE, RUN_ID, now=NOW)

    assert isinstance(result, Err) and "display name taken" in result.error
    assert any(getattr(r, "run_id", None) == RUN_ID for r in caplog.records)


def test_keep_does_not_rename_when_the_env_file_cannot_be_removed(gh):
    gh.ssh_results = [_done(rc=1, stderr="permission denied")]

    result = keep_sandbox(CODESPACE, RUN_ID, now=NOW)

    assert isinstance(result, Err) and "permission denied" in result.error
    assert gh.of("edit") == []


def test_marker_round_trips():
    assert kept_display_name(RUN_ID, EXPIRES) == MARKER
    assert kept_until(MARKER) == EXPIRES


def test_a_lookalike_name_is_not_a_marker():
    for name in ("kept-until-soon", "kept-until-20261218T143000Z-XYZ", MARKER + "x", "factory-run-abc"):
        assert kept_until(name) is None


def _listing(*pairs):
    return json.dumps([{"name": n, "displayName": d} for n, d in pairs])


def test_sweep_leaves_a_kept_codespace_alone_until_it_expires(gh, monkeypatch):
    gh.list_result = _done(stdout=_listing(("cs-kept", kept_display_name(RUN_ID, datetime.now(timezone.utc) + timedelta(hours=1)))))
    monkeypatch.setattr(codespaces, "_registry", lambda: _Registry(set()))

    codespaces.sweep_orphaned_sandboxes()

    assert gh.of("delete") == []


def test_sweep_deletes_a_kept_codespace_after_expiry(gh, monkeypatch):
    gh.list_result = _done(stdout=_listing(("cs-kept", kept_display_name(RUN_ID, datetime.now(timezone.utc) - timedelta(minutes=1)))))
    monkeypatch.setattr(codespaces, "_registry", lambda: _Registry(set()))

    codespaces.sweep_orphaned_sandboxes()

    assert _deleted(gh) == ["cs-kept"]


def test_sweep_never_touches_an_unparseable_kept_name(gh, monkeypatch):
    gh.list_result = _done(stdout=_listing(("cs-odd", "kept-until-2020-whatever")))
    monkeypatch.setattr(codespaces, "_registry", lambda: _Registry(set()))

    codespaces.sweep_orphaned_sandboxes()

    assert gh.of("delete") == []


def _deleted(gh) -> list[str]:
    return [c["argv"][c["argv"].index("-c") + 1] for c in gh.of("delete")]


def _kept(hours: int) -> str:
    return kept_display_name(RUN_ID, datetime.now(timezone.utc) + timedelta(hours=hours))


def test_sweep_deletes_orphans_and_expired_kept_and_spares_everything_else(gh, monkeypatch):
    gh.list_result = _done(stdout=_listing(
        ("cs-orphan", f"{codespaces.DISPLAY_PREFIX}gone"), ("cs-live", f"{codespaces.DISPLAY_PREFIX}active"),
        ("cs-expired", _kept(-1)), ("cs-fresh", _kept(1)), ("cs-user", "my own codespace"),
    ))
    monkeypatch.setattr(codespaces, "_registry", lambda: _Registry({"active"}))

    codespaces.sweep_orphaned_sandboxes()

    assert _deleted(gh) == ["cs-orphan", "cs-expired"]


def test_a_kept_codespace_is_not_an_orphan_while_its_run_is_active_nor_after_it_ends(gh, monkeypatch):
    # Its name no longer carries the run-tag prefix, so the registry never decides its fate; only the expiry does.
    gh.list_result = _done(stdout=_listing(("cs-kept", _kept(1))))
    for active in (set(), {RUN_ID}, {RUN_ID[:8]}):
        monkeypatch.setattr(codespaces, "_registry", lambda active=active: _Registry(active))
        codespaces.sweep_orphaned_sandboxes()

    assert _deleted(gh) == []


@pytest.mark.parametrize("failure", [_done(rc=1, stderr="forbidden"), subprocess.TimeoutExpired(["gh"], 120)])
def test_one_failed_delete_does_not_stop_the_sweep_of_the_rest(gh, monkeypatch, failure):
    gh.list_result = _done(stdout=_listing(("cs-first", _kept(-2)), ("cs-second", _kept(-1))))
    monkeypatch.setattr(codespaces, "_registry", lambda: _Registry(set()))
    outcomes = [failure, _done()]

    def delete(_argv):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    gh._delete = delete

    codespaces.sweep_orphaned_sandboxes()

    assert _deleted(gh) == ["cs-first", "cs-second"]


def test_sweep_does_nothing_while_the_registry_is_unhealthy(gh, monkeypatch):
    gh.list_result = _done(stdout=_listing(("cs-expired", _kept(-1))))
    monkeypatch.setattr(codespaces, "_registry", lambda: _Registry(set(), healthy=False))

    codespaces.sweep_orphaned_sandboxes()

    assert gh.calls == []


def test_expired_kept_is_pure_over_the_listing():
    listing = [{"name": "a", "displayName": MARKER}, {"name": "b", "displayName": "other"}]
    assert expired_kept(listing, EXPIRES + timedelta(seconds=1)) == [listing[0]]
    assert expired_kept(listing, EXPIRES - timedelta(seconds=1)) == []


def test_dispatcher_exposes_the_keep_hook_only_in_codespaces_mode(monkeypatch):
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "codespaces")
    assert kept_sandbox.can_keep_sandbox()
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "docker")
    assert not kept_sandbox.can_keep_sandbox()
