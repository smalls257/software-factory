import asyncio

import pytest

from factory.catalog_nodes.confirm_stack import NODE_IMPL
from factory.state import FactoryState


def run(params):
    return asyncio.run(NODE_IMPL.run(FactoryState(task="t", lifecycle_context={"params": params})))


def test_a_known_stack_reaches_state():
    out = run({"stack": "python"})

    assert (out.stack, out.error) == ("python", None)


@pytest.mark.parametrize("params, problem", [
    ({}, "no stack was set"), ({"stack": ""}, "no stack was set"),
    ({"stack": "${stack}"}, "no stack was set"), ({"stack": "cobol"}, "unknown stack"),
])
def test_anything_else_stops_and_lists_the_known_stacks(params, problem):
    out = run(params)

    assert problem in out.error and "python" in out.error and "typescript" in out.error
    assert out.stack is None
