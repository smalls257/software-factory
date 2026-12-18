"""Orphan sweep must kill containers whose run_id is not in the active-run set,
leave live runs alone, and skip destructive action when the registry is unhealthy."""
from __future__ import annotations

import subprocess
from unittest.mock import patch

from factory.agent_workspace.docker import sweep_orphaned_sandboxes


class _FakeRegistry:
    """Real-shaped stub: stateful, no MagicMock. Mirrors RunRegistry surface."""

    def __init__(self, *, healthy: bool, active: set[str] | None = None) -> None:
        self._healthy = healthy
        self._active = set(active or ())

    def is_healthy(self) -> bool:
        return self._healthy

    def active_ids(self) -> set[str]:
        return set(self._active)


def _completed(stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


def _build_docker_stub(
    ps_ids: str,
    inspect_map: dict[str, str],
    captured: list[list[str]],
    network_map: dict[str, str] | None = None,
):
    """Return a fake subprocess.run that routes by docker subcommand shape.

    `captured` accumulates the cmd argv of every call so tests can assert on
    the actual `docker rm` payload (real state, not mock call counts).
    `network_map` answers the "which internal network is this container on"
    inspect call — distinguished from the run_id-label inspect call by its
    distinct --format template (NetworkSettings vs Config.Labels).
    """
    network_map = network_map or {}

    def fake_run(cmd, *args, **kwargs):
        captured.append(list(cmd))
        if cmd[:3] == ["docker", "ps", "-q"]:
            return _completed(stdout=ps_ids)
        if cmd[:2] == ["docker", "inspect"] and "NetworkSettings" in cmd[3]:
            network = network_map.get(cmd[-1], "")
            return _completed(stdout=(network + " \n" if network else "\n"))
        if cmd[:2] == ["docker", "inspect"]:
            run_id = inspect_map.get(cmd[-1], "")
            return _completed(stdout=(run_id + "\n"))
        return _completed()
    return fake_run


def _rm_payload(calls: list[list[str]]) -> list[str]:
    """Flattened container-id args from every `docker rm -f -- ...` call."""
    ids: list[str] = []
    for cmd in calls:
        if cmd[:3] == ["docker", "rm", "-f"]:
            ids.extend(cmd[4:])
    return ids


def test_sweep_kills_orphaned_container_when_run_id_not_active():
    registry = _FakeRegistry(healthy=True, active={"run-live"})
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(
        ps_ids="c-orphan c-live\n",
        inspect_map={"c-orphan": "run-dead", "c-live": "run-live"},
        captured=calls,
    )

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry", return_value=registry):
        sweep_orphaned_sandboxes()

    assert _rm_payload(calls) == ["c-orphan"]


def test_sweep_is_noop_when_no_sandboxes():
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(ps_ids="", inspect_map={}, captured=calls)

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run):
        sweep_orphaned_sandboxes()

    assert _rm_payload(calls) == []


def test_sweep_skips_unlabelled_containers_even_when_active_set_is_empty():
    """Unlabelled sandboxes (pre-registry / non-Temporal runner path) stay alive."""
    registry = _FakeRegistry(healthy=True, active=set())
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(
        ps_ids="c1 c2\n",
        inspect_map={"c1": "", "c2": ""},
        captured=calls,
    )

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry", return_value=registry):
        sweep_orphaned_sandboxes()

    assert _rm_payload(calls) == [], "unlabelled containers must be left alone"


def test_sweep_kills_labelled_orphan_but_leaves_unlabelled():
    """Mixed containers: labelled run-dead gets reaped; unlabelled stays."""
    registry = _FakeRegistry(healthy=True, active={"run-live"})
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(
        ps_ids="c-dead c-bare c-live\n",
        inspect_map={"c-dead": "run-dead", "c-bare": "", "c-live": "run-live"},
        captured=calls,
    )

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry", return_value=registry):
        sweep_orphaned_sandboxes()

    assert _rm_payload(calls) == ["c-dead"]


def test_sweep_removes_orphans_egress_sidecar():
    """A reclaimed sandbox's egress sidecar must go with it — a sidecar
    outliving its run is a live egress path for a run that no longer exists
    (task #40, defect B)."""
    registry = _FakeRegistry(healthy=True, active=set())
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(
        ps_ids="c-orphan\n",
        inspect_map={"c-orphan": "run-dead"},
        captured=calls,
        network_map={"c-orphan": "proj_sandbox_internal"},
    )

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry", return_value=registry):
        sweep_orphaned_sandboxes()

    assert ["docker", "rm", "-f", "egress-run-dead"] in calls


def test_sweep_removes_orphans_internal_network():
    """The per-run `*_sandbox_internal` network must be reclaimed alongside
    the sandbox and its sidecar, or the egress perimeter for a dead run
    lingers as unused (but present) infrastructure."""
    registry = _FakeRegistry(healthy=True, active=set())
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(
        ps_ids="c-orphan\n",
        inspect_map={"c-orphan": "run-dead"},
        captured=calls,
        network_map={"c-orphan": "proj_sandbox_internal"},
    )

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry", return_value=registry):
        sweep_orphaned_sandboxes()

    assert ["docker", "network", "rm", "proj_sandbox_internal"] in calls


def test_sweep_skips_network_removal_when_container_has_no_internal_network():
    """A container with no `_sandbox_internal`-suffixed network (unexpected
    shape, already torn down) must not produce a bogus `docker network rm`."""
    registry = _FakeRegistry(healthy=True, active=set())
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(
        ps_ids="c-orphan\n",
        inspect_map={"c-orphan": "run-dead"},
        captured=calls,
        network_map={},
    )

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry", return_value=registry):
        sweep_orphaned_sandboxes()

    assert not any(cmd[:2] == ["docker", "network"] for cmd in calls)


def test_sweep_reclaims_second_orphan_after_first_networks_rm_fails():
    """A network-rm failure (already gone, or still in use) for one orphan
    must not abort reclaiming the rest — each orphan's cleanup is independent."""
    registry = _FakeRegistry(healthy=True, active=set())
    calls: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        if cmd[:3] == ["docker", "ps", "-q"]:
            return _completed(stdout="c-1 c-2\n")
        if cmd[:2] == ["docker", "inspect"] and "NetworkSettings" in cmd[3]:
            network = {"c-1": "proj1_sandbox_internal", "c-2": "proj2_sandbox_internal"}[cmd[-1]]
            return _completed(stdout=network + " \n")
        if cmd[:2] == ["docker", "inspect"]:
            run_id = {"c-1": "run-1", "c-2": "run-2"}[cmd[-1]]
            return _completed(stdout=run_id + "\n")
        if cmd[:3] == ["docker", "network", "rm"] and cmd[3] == "proj1_sandbox_internal":
            return _completed(returncode=1)  # simulate "network still in use"
        return _completed()

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry", return_value=registry):
        sweep_orphaned_sandboxes()

    assert ["docker", "network", "rm", "proj2_sandbox_internal"] in calls
    assert ["docker", "rm", "-f", "egress-run-1"] in calls
    assert ["docker", "rm", "-f", "egress-run-2"] in calls


def test_sweep_is_noop_when_registry_unhealthy():
    """Registry unreachable → skip this cycle (don't risk killing live runs)."""
    registry = _FakeRegistry(healthy=False)
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(
        ps_ids="c1 c2\n",
        inspect_map={"c1": "run-a", "c2": "run-b"},
        captured=calls,
    )

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry", return_value=registry):
        sweep_orphaned_sandboxes()

    assert _rm_payload(calls) == [], "must not rm anything when registry is unhealthy"


def test_sweep_never_destroys_when_real_registry_cannot_read_its_key():
    """Regression for the live incident: commit ca3fb6cd moved the registry
    to a sorted set without migrating the production key, so every op raised
    WRONGTYPE, active_ids() came back empty, and the sweep reaped a live
    sandbox mid-run (test_writer stage) believing it was orphaned.

    Uses the REAL RunRegistry (not the _FakeRegistry stub) against a key that
    still holds the legacy plain-SET type, so is_healthy() must detect the
    read failure itself — this is what closes the hole, not the stub."""
    from redis.exceptions import ResponseError

    from factory.run_registry import RunRegistry

    class _WrongTypeKeyRedis:
        """A backend that connects fine (ping succeeds) but whose registry
        key is the wrong type for every read — the exact shape of the
        deployed key ca3fb6cd left behind."""

        def ping(self) -> bool:
            return True

        def zscore(self, key: str, value: str) -> float | None:
            raise ResponseError(
                "WRONGTYPE Operation against a key holding the wrong kind of value"
            )

    registry = RunRegistry(redis_client=_WrongTypeKeyRedis(), key="factory:active_runs")
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(
        ps_ids="c-live\n",
        inspect_map={"c-live": "run-live"},
        captured=calls,
    )

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry", return_value=registry):
        sweep_orphaned_sandboxes()

    assert _rm_payload(calls) == [], "must never destroy when the real registry can't read its key"


def test_sweep_lists_only_sandboxes_owned_by_this_stack(monkeypatch):
    """Another stack's containers share the daemon; they must never be candidates."""
    monkeypatch.setenv("FACTORY_STACK_ROLE", "e2e")
    calls: list[list[str]] = []
    fake_run = _build_docker_stub(ps_ids="", inspect_map={}, captured=calls)

    with patch("factory.agent_workspace.docker.subprocess.run", side_effect=fake_run), \
         patch("factory.agent_workspace.docker._registry",
               return_value=_FakeRegistry(healthy=True)):
        sweep_orphaned_sandboxes()

    listing = next(cmd for cmd in calls if cmd[:3] == ["docker", "ps", "-q"])
    assert "label=factory.sandbox=true" in listing
    assert "label=factory.stack=e2e" in listing
