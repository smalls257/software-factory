"""GATE-1: nothing writes factory:gate-events, so the polling gate must fail at start, not hang an hour."""

from __future__ import annotations

import pytest

from factory.nodes.wait_for_approval import ACTION, wait_for_approval_node


def test_running_the_polling_node_fails_loudly_and_names_the_suspension_contract():
    with pytest.raises(RuntimeError, match="suspends"):
        wait_for_approval_node({"run_id": "run-1"})


def test_the_catalog_registration_stays_so_pinned_loops_still_resolve():
    assert ACTION.name == "wait_for_approval"
    assert ACTION.node_type == "gate"
