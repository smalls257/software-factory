"""Unit tests for deploy_smoke decision logic — no docker, no subprocess."""

from __future__ import annotations

import importlib

from factory.nodes import deploy_smoke


def _reload(monkeypatch, **env):
    """Reload the module with env applied so module-level _ENABLED etc. re-read."""
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return importlib.reload(deploy_smoke)


# ── should_run_smoke: skip conditions are loud, explicit, and never a verdict ──

def test_skips_when_disabled(monkeypatch):
    mod = _reload(monkeypatch, FACTORY_DEPLOY_SMOKE="0")
    out = mod.should_run_smoke(container_id="c", dockerfile_present=True, docker_available=True)
    assert out is not None and out.skipped and out.ok


def test_skips_when_no_dockerfile(monkeypatch):
    mod = _reload(monkeypatch, FACTORY_DEPLOY_SMOKE="1")
    out = mod.should_run_smoke(container_id="c", dockerfile_present=False, docker_available=True)
    assert out is not None and out.skipped


def test_skips_when_no_sandbox(monkeypatch):
    mod = _reload(monkeypatch, FACTORY_DEPLOY_SMOKE="1")
    out = mod.should_run_smoke(container_id=None, dockerfile_present=True, docker_available=True)
    assert out is not None and out.skipped


def test_skips_when_docker_unavailable(monkeypatch):
    mod = _reload(monkeypatch, FACTORY_DEPLOY_SMOKE="1")
    out = mod.should_run_smoke(container_id="c", dockerfile_present=True, docker_available=False)
    assert out is not None and out.skipped


def test_proceeds_when_all_conditions_met(monkeypatch):
    mod = _reload(monkeypatch, FACTORY_DEPLOY_SMOKE="1")
    out = mod.should_run_smoke(container_id="c", dockerfile_present=True, docker_available=True)
    assert out is None  # None == proceed to actually run the smoke


# ── evaluate_probe: 2xx is the only pass ───────────────────────────────────────

def test_probe_2xx_passes():
    assert deploy_smoke.evaluate_probe(200).ok
    assert deploy_smoke.evaluate_probe(204).ok


def test_probe_500_fails_with_detail():
    out = deploy_smoke.evaluate_probe(500)
    assert not out.ok and "500" in out.detail


def test_probe_404_fails():
    # A 404 means the server is up but the health contract is unmet — still a fail.
    assert not deploy_smoke.evaluate_probe(404).ok


def test_probe_never_responded_fails():
    out = deploy_smoke.evaluate_probe(None)
    assert not out.ok and "not serving" in out.detail


# ── _host_port_for: must be process-stable (not builtin salted hash) ───────────

def test_host_port_is_stable_across_processes():
    # Python's builtin hash(str) is salted per-process (PYTHONHASHSEED), so a port
    # derived from it differs across workers/restarts — defeating collision avoidance.
    # Pin to a stable hashlib derivation so the same run_id always maps to the same port.
    import hashlib
    rid = "run-abc-123"
    expected = deploy_smoke._HOST_PORT_BASE + (
        int(hashlib.sha1(rid.encode()).hexdigest(), 16) % deploy_smoke._HOST_PORT_SPAN
    )
    assert deploy_smoke._host_port_for(rid) == expected


def test_host_port_in_range():
    p = deploy_smoke._host_port_for("anything")
    assert deploy_smoke._HOST_PORT_BASE <= p < deploy_smoke._HOST_PORT_BASE + deploy_smoke._HOST_PORT_SPAN
