"""A run pauses inside a nested loop, and continues from that step once a person answers."""
from __future__ import annotations

import json
import subprocess

import pytest

import factory.cycle_runner as cr
from factory.cycle_pause import published_commit
from factory.isolation.none import NoIsolation
from factory.node_executor import NodeRunResult
from factory.tests.test_cycle_runner import _claim, _OrchestratorStub, _stub_lifecycle
from factory.workspace_prep import prepare_branch

OK = {"field": "error", "op": "is_null"}
FAILED = {"field": "error", "op": "is_not_null"}


def _step(name, **config):
    return {"id": name, "kind": "action", "name": name, "version": 1, "config": {"function_ref": f"x:{name}", **config}}


def _chain(*nodes, outputs=()):
    targets = [n["id"] for n in nodes[1:]] + ["END"]
    edges = [e for n, t in zip(nodes, targets) for e in (
        {"source": n["id"], "target": t, "condition": OK}, {"source": n["id"], "target": "END", "condition": FAILED})]
    return {"entry_node": nodes[0]["id"], "nodes": list(nodes), "edges": edges, "outputs": list(outputs)}


def _loop(name, *nodes, outputs=()):
    return {"id": name, "kind": "loop", "name": name, "version": 1, "config": {}, "closure": _chain(*nodes, outputs=outputs)}


def _gate(name):
    return _step(name, suspends=True)


DELIVER = _chain(
    _loop("build", _step("code"), _loop("review", _step("read"), _gate("approve_code")), _step("merge"), outputs=["pr_url"]),
    _loop("deploy", _gate("approve_deploy"), _step("ship")),
    outputs=["pr_url"],
)


class _Delivery:
    """Drives one run the way the orchestrator does: what it saved at a pause comes back with the next claim."""

    def __init__(self, monkeypatch):
        _stub_lifecycle(monkeypatch, container_id="new-sandbox", workspace="/tmp/new")
        self.ran, self.seen = [], {}

    async def _run_step(self, state, *, run_id, node_config, execution_trust):
        name = node_config["node_name"]
        self.ran.append(name)
        self.seen[name] = state
        patches = {"code": {"last_commit_sha": "sha-1", "pr_url": "https://pr/1"}, "merge": {"pr_merged": True}}
        return NodeRunResult(patch=patches.get(name, {}))

    async def claim(self, saved=None, decision=None):
        self.ran.clear()
        state = {**saved["state_json"], "gate_decision": decision} if saved else None
        claim = _claim(resume_node_id=saved and saved["gate_node_id"], state_json=state)
        claim["pin"]["closure"] = json.loads(json.dumps(DELIVER))
        stub = _OrchestratorStub()
        outcome = await cr.run_claimed_cycle(claim, stub.client, heartbeat_interval_s=60.0, node_runner=self._run_step)
        return outcome, next((body for kind, body in stub.events if kind in ("suspend-gate", "complete")), None)


@pytest.mark.asyncio
async def test_a_run_pauses_in_two_phases_and_repeats_nothing(monkeypatch):
    delivery = _Delivery(monkeypatch)

    outcome, paused = await delivery.claim()
    assert (outcome, delivery.ran) == ("suspended", ["code", "read"])
    assert paused["gate_node_id"] == "build"
    assert "build / review / approve_code" in paused["message"]

    outcome, paused_again = await delivery.claim(paused, {"approved": True})
    assert (outcome, delivery.ran) == ("suspended", ["merge"])
    assert delivery.seen["merge"]["last_commit_sha"] == "sha-1"
    assert delivery.seen["merge"]["container_id"] == "new-sandbox"
    assert "deploy / approve_deploy" in paused_again["message"]
    assert paused_again["pr_url"] == "https://pr/1", "the person deciding needs the link"

    outcome, finished = await delivery.claim(paused_again, {"approved": True})
    assert (outcome, delivery.ran) == ("ok", ["ship"])
    assert finished["outputs"] == {"pr_url": "https://pr/1"}


@pytest.mark.asyncio
async def test_a_rejection_inside_a_nested_loop_stops_the_run(monkeypatch):
    delivery = _Delivery(monkeypatch)
    _, paused = await delivery.claim()

    outcome, finished = await delivery.claim(paused, {"approved": False, "reason": "wrong scope"})

    assert (outcome, delivery.ran) == ("failed", [])
    assert "wrong scope" in finished["error"]


@pytest.mark.asyncio
async def test_a_paused_run_claimed_without_an_answer_pauses_again(monkeypatch):
    delivery = _Delivery(monkeypatch)
    _, paused = await delivery.claim()

    outcome, again = await delivery.claim(paused, None)

    assert (outcome, delivery.ran) == ("suspended", [])
    assert again["message"] == paused["message"]


@pytest.mark.asyncio
async def test_the_saved_pause_holds_no_credentials_and_knows_the_pushed_commit(monkeypatch):
    _, paused = await _Delivery(monkeypatch).claim()
    pause = paused["state_json"]["nested_pause"]
    while pause:
        assert not {"provider_env", "container_id", "workspace"} & set(pause["state"])
        pause = pause["inner"]
    assert published_commit(paused["state_json"]) == "sha-1", "pushed by the loop around the paused one"


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def cloned_repo(tmp_path, monkeypatch):
    """A fresh clone of a repository whose agent branch already has one pushed commit."""
    monkeypatch.setattr("factory.isolation.get_isolation", NoIsolation)
    origin, clone = tmp_path / "origin", tmp_path / "clone"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    _git(origin, "commit", "-q", "--allow-empty", "-m", "start")
    _git(origin, "checkout", "-q", "-b", "agent/x")
    (origin / "feature.py").write_text("done = True")
    _git(origin, "add", "-A")
    _git(origin, "commit", "-q", "-m", "feature")
    pushed = _git(origin, "rev-parse", "HEAD")
    _git(origin, "checkout", "-q", "main")
    _git(tmp_path, "clone", "-q", str(origin), str(clone))
    return clone, pushed


def test_a_resumed_run_keeps_the_work_it_pushed(cloned_repo):
    clone, pushed = cloned_repo
    prepare_branch(str(clone), "agent/x", pushed)
    assert (clone / "feature.py").exists() and _git(clone, "branch", "--show-current") == "agent/x"


def test_a_new_run_starts_from_main(cloned_repo):
    clone, _ = cloned_repo
    prepare_branch(str(clone), "agent/x")
    assert not (clone / "feature.py").exists()


def test_a_missing_commit_stops_the_resume(cloned_repo):
    clone, _ = cloned_repo
    with pytest.raises(RuntimeError, match="cannot continue agent/x"):
        prepare_branch(str(clone), "agent/x", "0" * 40)


def test_a_new_run_is_on_its_own_branch(cloned_repo):
    clone, _ = cloned_repo
    prepare_branch(str(clone), "agent/new")
    assert _git(clone, "branch", "--show-current") == "agent/new"


def test_a_new_run_stops_when_main_cannot_be_brought_up_to_date(cloned_repo):
    # Before, every step of a new run's setup was unchecked: a failure left the run on main, and the
    # commit step later pushed a branch that did not exist.
    clone, _ = cloned_repo
    _git(clone, "remote", "set-url", "origin", str(clone.parent / "gone"))
    with pytest.raises(RuntimeError, match="cannot bring main up to date"):
        prepare_branch(str(clone), "agent/new")


def test_a_sandboxed_run_sets_up_its_branch_inside_the_sandbox(cloned_repo, monkeypatch):
    clone, _ = cloned_repo
    commands = []

    def exec_in_sandbox(container_id, cmd, cwd=None, timeout=None):
        commands.append((container_id, cwd, cmd))
        return subprocess.run(cmd, cwd=clone, capture_output=True, text=True)

    monkeypatch.setattr("factory.agent_workspace.exec_in_sandbox", exec_in_sandbox)
    prepare_branch("/host/path/not/used", "agent/new", container_id="c1")

    assert {(c, cwd) for c, cwd, _ in commands} == {("c1", "/workspace/repo")}
    assert _git(clone, "branch", "--show-current") == "agent/new"
