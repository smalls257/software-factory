"""Tests for `PhaseBuilder.to_payload`'s lifecycle-ref pinning (composition-core
slice 3, Fable ruling #2 follow-through, task F1).

A phase's `lifecycles=[...]` entry is loop-kind by construction — a phase
cannot name any other kind of thing. `to_payload` must therefore prefix a
literal (non-`${slot}`) entry with the `loop:` kind so it matches
context-service's `pin_resolver` grammar ("kind:name@version"), without
making the author spell the kind themselves. `${slot}` placeholders must
pass through untouched — their value does not exist until pin-cut (the
ruling: "the system resolves refs exactly once, at pin-cut").
"""
from factory_sdk.dsl.phase import phase


class TestLifecycleRefPinning:
    def test_a_pinned_literal_lifecycle_ref_gets_the_loop_kind_prefix(self):
        payload = phase("intake", type="lifecycle", lifecycles=["intake@1"]).to_payload(order=0)

        assert payload["lifecycles"] == [{"ref": "loop:intake@1"}]

    def test_a_bare_literal_lifecycle_ref_is_prefixed_but_still_unpinned(self):
        """This function only marks *which kind* a ref is — it does not
        validate that the ref is pinned. `"intake"` becomes `"loop:intake"`,
        which still lacks `@version` and fails context-service's publish-time
        grammar gate; that gate's job, not this one's."""
        payload = phase("intake", type="lifecycle", lifecycles=["intake"]).to_payload(order=0)

        assert payload["lifecycles"] == [{"ref": "loop:intake"}]

    def test_a_slot_placeholder_passes_through_unprefixed(self):
        payload = phase(
            "develop", type="lifecycle", lifecycles=["${dev_lifecycle}"]
        ).to_payload(order=0)

        assert payload["lifecycles"] == [{"ref": "${dev_lifecycle}"}]

    def test_multiple_lifecycles_are_each_pinned_independently(self):
        payload = phase(
            "mixed", type="lifecycle", lifecycles=["intake@2", "${dev_lifecycle}"]
        ).to_payload(order=0)

        assert payload["lifecycles"] == [
            {"ref": "loop:intake@2"},
            {"ref": "${dev_lifecycle}"},
        ]

    def test_no_lifecycles_declared_produces_an_empty_list(self):
        payload = phase("gate_only", type="gate").to_payload(order=0)

        assert payload["lifecycles"] == []
