"""go stack identity — the facts the vocabulary derives from."""

from factory.stacks._shared.stack_spec import StackSpec

SPEC = StackSpec(
    name="go_builder",
    stack_label="go",
    gate_node="check_go",
)
