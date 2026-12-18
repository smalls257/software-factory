"""python stack identity — the facts the vocabulary derives from."""

from factory.stacks._shared.stack_spec import StackSpec

SPEC = StackSpec(
    name="autonomous_coder_python",
    stack_label="python",
    sandbox_image="software-factory-sandbox-python:latest",
    gate_node="check_python",
)
