"""A person's reason for rejecting a pull request must arrive in the coder's next task."""
import pytest

from factory.catalog_nodes.request_rework import NODE_IMPL
from factory.cycle_checkpoint import gate_decision_patch
from factory.state import FactoryState


@pytest.mark.asyncio
async def test_the_reason_becomes_the_coders_feedback():
    at_the_gate = FactoryState(task="t", repo="o/r", workspace="/w", review_passed=True,
                               review_summary="Looks good.", check_outcome="passed")
    rejected = at_the_gate.model_copy(update=gate_decision_patch({"approved": False, "reason": "the list never updates"}))

    after = await NODE_IMPL.run(rejected)

    assert "the list never updates" in after.feedback_reason
    assert after.error is None and after.rework_count == 1
