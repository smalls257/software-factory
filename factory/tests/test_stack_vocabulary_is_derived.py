"""The stack vocabulary is discovered, never enumerated."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from factory.stacks._shared import canonical_stacks as vocab
from factory.stacks._shared.stack_spec import StackSpec


def _meta(name: str, stack_label: str = "", **kw) -> StackSpec:
    return StackSpec(name=name, stack_label=stack_label, **kw)


@contextmanager
def _discovering(*extra: StackSpec):
    """Present the real stacks plus `extra` as the discovered set."""
    real = tuple(vocab._discovered_specs())
    vocab._discovered_specs.cache_clear()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(vocab, "_discovered_specs", lambda: real + extra)
        yield
    vocab._discovered_specs.cache_clear()


class TestVocabularyComesFromTheStacks:

    def test_declared_stacks_are_every_stack_label(self):
        declared = vocab._declared_stacks([
            _meta("a", stack_label="rust"),
            _meta("b", stack_label="cobol"),
        ])
        assert declared == ("cobol", "rust")

    def test_a_spec_with_no_stack_label_declares_no_stack(self):
        assert vocab._declared_stacks([_meta("catalog")]) == ()

    def test_stack_images_are_keyed_by_stack_not_by_spec_identity(self):
        images = vocab._stack_images([
            _meta("autonomous_coder_python", stack_label="python", sandbox_image="img-py"),
        ])
        assert images == {"python": "img-py"}


class TestAStackCanBeDeclaredWithoutBeingProvisionable:

    def test_a_stack_with_no_image_is_declared_but_unprovisionable(self):
        metas = [_meta("go_builder", stack_label="go")]
        assert vocab._declared_stacks(metas) == ("go",)
        assert vocab._stack_images(metas) == {}


class TestAnIncoherentDeclarationIsRejected:

    def test_two_specs_claiming_one_stack_with_different_images_raises(self):
        with pytest.raises(ValueError) as exc_info:
            vocab._stack_images([
                _meta("a", stack_label="dotnet", sandbox_image="img-one"),
                _meta("b", stack_label="dotnet", sandbox_image="img-two"),
            ])
        message = str(exc_info.value)
        assert "dotnet" in message
        assert "img-one" in message and "img-two" in message

    def test_two_specs_agreeing_on_one_stack_is_allowed(self):
        images = vocab._stack_images([
            _meta("a", stack_label="dotnet", sandbox_image="img"),
            _meta("b", stack_label="dotnet", sandbox_image="img"),
        ])
        assert images == {"dotnet": "img"}

    def test_an_image_without_a_stack_label_raises(self):
        with pytest.raises(ValueError) as exc_info:
            vocab._stack_images([_meta("orphan", sandbox_image="img")])
        assert "orphan" in str(exc_info.value)


class TestTheRealStacksAreCoherent:

    def test_every_shipped_stack_declares_a_coherent_vocabulary(self):
        vocab.stack_images()
        vocab.canonical_stacks()

    def test_the_three_provisionable_stacks_are_the_three_with_dockerfiles(self):
        assert set(vocab.stack_images()) == {"dotnet", "python", "typescript"}

    def test_go_and_generic_remain_declared_but_unprovisionable(self):
        declared = set(vocab.canonical_stacks())
        assert {"go", "generic"} <= declared
        assert not ({"go", "generic"} & set(vocab.stack_images()))


class TestAddingAStackRequiresNoEditsElsewhere:

    def test_a_newly_discovered_stack_appears_in_every_derived_map(self):
        rust = _meta(
            "rust_builder",
            stack_label="rust",
            sandbox_image="software-factory-sandbox-rust:latest",
            gate_node="gate_rust",
        )
        metas = list(vocab._discovered_specs()) + [rust]

        assert "rust" in vocab._declared_stacks(metas)
        assert vocab._stack_images(metas)["rust"] == "software-factory-sandbox-rust:latest"

    def test_the_sandbox_image_lookup_resolves_a_newly_discovered_stack(self):
        from factory.agent_workspace.docker import _sandbox_image

        rust = _meta("rust_builder", stack_label="rust",
                     sandbox_image="img-rust", gate_node="gate_rust")
        with _discovering(rust):
            assert _sandbox_image("rust") == "img-rust"

    def test_the_lookup_still_rejects_a_stack_nobody_declared(self):
        from factory.agent_workspace.docker import _sandbox_image

        rust = _meta("rust_builder", stack_label="rust",
                     sandbox_image="img-rust", gate_node="gate_rust")
        with _discovering(rust):
            with pytest.raises(ValueError):
                _sandbox_image("cobol")
