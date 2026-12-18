"""Stack -> sandbox image selection (tracker #30, canonicalised in #61).

Failure modes fixed here:
  1. (#30) The mapping had no python image — a python-stack run silently executed
     inside the dotnet sandbox (wrong toolchain, agent flails for
     environmental reasons with zero signal).
  2. (#30) `.get(x, default)` converted "no image for this stack" into "here's a
     different image" for ANY unmapped stack, not just python. An unknown
     non-empty stack must now raise, naming the stack and the known
     mappings. An absent/empty stack (legacy runs carry none) keeps the
     default image but must log a WARNING so the fallback is visible.
  3. (#61) `_STACK_IMAGES` used to be keyed by the UNION of canonical stack
     labels ("python") AND blueprint identities ("typescript_builder",
     "autonomous_coder_python") because `blueprints.stack` carried identities,
     not stacks. seed_blueprints.py now emits canonical values (see
     factory/stacks/_shared/canonical_stacks.py) and a context-service
     migration backfills existing rows, so `_STACK_IMAGES` collapses to
     canonical keys only — identity-keyed entries are gone.
"""

from __future__ import annotations

import logging
import os

import pytest

from factory.agent_workspace.docker import _sandbox_image
from factory.stacks._shared.canonical_stacks import canonical_stacks, stack_images


class TestSandboxImageMapping:
    def test_python_stack_returns_python_image(self):
        assert _sandbox_image("python") == "software-factory-sandbox-python:latest"

    def test_typescript_stack_returns_nextjs_image(self):
        assert _sandbox_image("typescript") == "software-factory-sandbox-nextjs:latest"

    def test_dotnet_stack_returns_dotnet_image(self):
        assert _sandbox_image("dotnet") == "software-factory-sandbox-dotnet:latest"

    def test_legacy_identity_values_no_longer_resolve(self):
        # These were the pre-#61 accidental identity vocabulary. They must no
        # longer silently resolve — that was the two wrong-container bugs.
        for legacy_identity in ("typescript_builder", "autonomous_coder_python"):
            with pytest.raises(ValueError):
                _sandbox_image(legacy_identity)

    def test_unknown_stack_raises_naming_stack_and_known_mappings(self):
        with pytest.raises(ValueError) as exc_info:
            _sandbox_image("rust")
        message = str(exc_info.value)
        assert "rust" in message
        assert "dotnet" in message
        assert "python" in message
        assert "typescript" in message

    def test_go_stack_is_declared_without_an_image_and_still_raises(self):
        # Tracker #66 removed go from the canonical list by hand, which made
        # it read as an "unknown stack" — untrue, and it sent the operator
        # looking for a typo. The vocabulary is now derived from what stacks
        # declare, so go is recognized (factory/stacks/go/ is a real pipeline)
        # and simply has no image built. Still fails loud; the branch it takes
        # now names the actual fix.
        with pytest.raises(ValueError) as exc_info:
            _sandbox_image("go")
        message = str(exc_info.value)
        assert "go" in message
        assert "unknown sandbox stack" not in message.lower()
        assert "factory/stacks/go/blueprint.py" in message

    def test_generic_stack_is_declared_without_an_image_and_still_raises(self):
        # See test_go_stack_is_declared_without_an_image_and_still_raises.
        with pytest.raises(ValueError) as exc_info:
            _sandbox_image("generic")
        message = str(exc_info.value)
        assert "generic" in message
        assert "unknown sandbox stack" not in message.lower()
        assert "factory/stacks/generic/blueprint.py" in message

    def test_empty_stack_raises_instead_of_falling_back(self):
        with pytest.raises(ValueError) as exc_info:
            _sandbox_image("")
        assert "no sandbox stack" in str(exc_info.value).lower()

    def test_none_stack_raises_instead_of_falling_back(self):
        with pytest.raises(ValueError) as exc_info:
            _sandbox_image(None)
        assert "no sandbox stack" in str(exc_info.value).lower()

    def test_absent_stack_does_not_read_as_an_unknown_one(self):
        """"Nothing upstream set a stack" and "you named a stack we don't
        know" have different fixes -- populate the caller vs. register an
        image. Collapsing them into one message sends the operator to the
        wrong file, so the absent case must not borrow the unknown wording."""
        with pytest.raises(ValueError) as exc_info:
            _sandbox_image(None)
        assert "unknown sandbox stack" not in str(exc_info.value).lower()

    def test_no_stack_never_yields_an_image(self):
        """The fallback's actual harm: an absent stack produced a *runnable*
        dotnet container, so a python run failed as agent incompetence rather
        than as a provisioning error. No return value is acceptable here."""
        for absent in ("", None):
            with pytest.raises(ValueError):
                _sandbox_image(absent)


class TestCanonicalStackVocabulary:
    """Tracker #66 hand-deleted go and generic from the vocabulary because
    neither has a sandbox image and the taxonomy shouldn't advertise a
    capability nothing implements. Both sets are now derived, which lets the
    two facts be stated separately instead of collapsed: go IS a declared
    stack (its pipeline exists and runs) and is NOT provisionable. Collapsing
    them cost the precise error — _missing_image_error can only say "declared
    but no image built" if something still records that it was declared."""

    def test_only_stacks_with_a_built_image_are_provisionable(self):
        assert set(stack_images()) == {"dotnet", "python", "typescript"}

    def test_the_vocabulary_still_admits_stacks_that_have_no_image(self):
        assert {"go", "generic"} <= set(canonical_stacks())

    def test_an_imageless_stack_is_rejected_as_declared_not_as_unknown(self):
        with pytest.raises(ValueError) as exc_info:
            _sandbox_image("go")
        message = str(exc_info.value)
        assert "Unknown sandbox stack" not in message
        assert "factory/stacks/go/blueprint.py" in message


class TestNoFallbackSurvivesOneLayerUp:
    """Deleting the `.get(x, default)` inside _sandbox_image is not enough on
    its own: `create_sandbox(image=None)` used to call `_sandbox_image(None)`
    to fill in the blank, which is the same fallback wearing a default
    argument. These pin the decision at the boundary that actually needs an
    image — docker mode — while leaving local mode, which has no image
    concept at all, alone."""

    def test_docker_create_sandbox_requires_an_image(self):
        import inspect
        from factory.agent_workspace.docker import create_sandbox
        image_param = inspect.signature(create_sandbox).parameters["image"]
        assert image_param.default is inspect.Parameter.empty, (
            "an optional image is a fallback: the default has to be resolved "
            "from something, and nothing upstream knows the stack"
        )

    def test_dispatcher_refuses_docker_mode_without_an_image(self):
        from unittest.mock import patch
        import factory.agent_workspace.dispatcher as dispatcher

        with patch.dict(os.environ, {"FACTORY_SANDBOX_MODE": "docker"}):
            with pytest.raises(ValueError) as exc_info:
                dispatcher.create_sandbox("https://github.com/org/repo", "main", {}, run_id="r1")
        assert "image" in str(exc_info.value).lower()

    def test_dispatcher_still_allows_local_mode_without_an_image(self):
        """Guard against over-correcting: local mode clones onto the host and
        has no container to choose, so requiring an image there would invent
        a constraint rather than remove a fallback."""
        from unittest.mock import patch
        import factory.agent_workspace.dispatcher as dispatcher

        with patch.dict(os.environ, {"FACTORY_SANDBOX_MODE": "local"}), \
             patch("factory.agent_workspace.local.create_sandbox", return_value=(None, "/tmp/x")) as local_fn:
            container_id, workspace = dispatcher.create_sandbox(
                "https://github.com/org/repo", "main", {}, run_id="r1",
            )
        assert local_fn.called
        assert container_id is None


class TestStackIsRequiredOnlyWhereASandboxIsBuilt:
    """`ExecuteBlueprintInput.Stack` stays optional on the model on purpose:
    a lifecycle-only run has no RepoUrl, never provisions a container, and has
    no toolchain to choose. Requiring it there would invent a constraint rather
    than remove a fallback. The guard belongs at _provision_sandbox, which only
    repo-backed runs reach."""

    def test_repo_backed_run_without_a_stack_fails_at_provisioning(self):
        import asyncio
        from unittest.mock import patch

        from factory.pipeline_setup import _provision_sandbox
        from factory.cycle_input import LoopCycleInput

        inp = LoopCycleInput(
            TaskId="t1", RunId="r1", PinId="p1", ContentHash="h1", CycleNumber=0,
            Closure={}, Repo="o/r", Description="d", RepoUrl="https://x/y.git",
        )
        with patch("factory.agent_workspace.docker.create_sandbox",
                   side_effect=AssertionError("a stackless run must never reach create_sandbox")):
            with pytest.raises(ValueError) as exc_info:
                asyncio.run(_provision_sandbox(inp, None, {}))
        assert "no sandbox stack" in str(exc_info.value).lower()
