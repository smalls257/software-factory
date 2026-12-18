"""What a person reads when a run pauses must tell them what they are approving."""
from factory.cycle_checkpoint import _what_is_being_approved
from factory.state import FactoryState


def _state(**fields):
    return FactoryState(task="t", repo="o/r", workspace="/w", **fields)


def test_a_triaged_ticket_shows_its_proposed_scope():
    message = _what_is_being_approved("wait_for_approval", _state(agent_report={"summary": "Adds due dates."}))
    assert "Adds due dates." in message


def test_a_pull_request_keeps_its_risk_classification():
    waiting = _state(agent_report={"summary": "Looks fine."}, pr_url="https://x/1", pr_classification="needs_human_review")
    assert "needs_human_review" in _what_is_being_approved("wait_for_approval", waiting)
