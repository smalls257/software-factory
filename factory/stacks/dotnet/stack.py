"""dotnet stack identity — the facts the vocabulary derives from."""

from factory.stacks._shared.stack_spec import StackSpec

SPEC = StackSpec(
    name="dotnet_builder",
    stack_label="dotnet",
    sandbox_image="software-factory-sandbox-dotnet:latest",
    gate_node="check_dotnet",
)
