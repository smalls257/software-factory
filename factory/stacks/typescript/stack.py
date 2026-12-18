"""typescript stack identity — the facts the vocabulary derives from."""

from factory.stacks._shared.stack_spec import StackSpec

SPEC = StackSpec(
    name="typescript_builder",
    stack_label="typescript",
    sandbox_image="software-factory-sandbox-nextjs:latest",
    gate_node="check_typescript",
)
