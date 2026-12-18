from types import SimpleNamespace

import pytest

from src.starter_kit import order_loops_by_dependency

from .kit_fixtures import loop_payload


def _loop(name, children=()):
    return SimpleNamespace(name=name, definition=loop_payload(name, list(children)))


def test_children_come_before_parents():
    ordered = order_loops_by_dependency([_loop("top", ["mid"]), _loop("mid", ["leaf"]), _loop("leaf")])
    assert [loop.name for loop in ordered] == ["leaf", "mid", "top"]


def test_phase_lifecycle_refs_count_as_dependencies():
    phased = SimpleNamespace(name="phased", definition={"graph": {"phases": [{"lifecycles": [{"ref": "loop:leaf@1"}]}]}})
    assert [loop.name for loop in order_loops_by_dependency([phased, _loop("leaf")])] == ["leaf", "phased"]


def test_cycle_raises():
    with pytest.raises(ValueError, match="cycle"):
        order_loops_by_dependency([_loop("a", ["b"]), _loop("b", ["a"])])


def test_reference_to_loop_outside_kit_raises():
    with pytest.raises(ValueError, match="ghost"):
        order_loops_by_dependency([_loop("a", ["ghost"])])
