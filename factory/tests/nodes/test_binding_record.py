"""The record must describe the env the subprocess actually got.

The generic dispatch arm applies further layers after resolve_model_binding.
A record that echoed the resolver would report a model the node never ran on.
"""
from factory.nodes._shared import ModelBinding, binding_record


def _binding(model="M-catalog", provider="P-catalog"):
    return ModelBinding(
        env={"PI_MODEL": model, "PI_PROVIDER": provider},
        model=model,
        provider=provider,
        model_source="catalog",
        provider_source="catalog",
    )


def test_record_uses_the_resolver_label_when_the_final_env_agrees():
    env = {"PI_MODEL": "M-catalog", "PI_PROVIDER": "P-catalog"}

    record = binding_record(env, _binding())

    assert record == {
        "resolved_model": "M-catalog",
        "resolved_provider": "P-catalog",
        "model_source": "catalog",
        "provider_source": "catalog",
    }


def test_record_reports_the_overriding_layer_not_the_resolver():
    """A later layer won; the record must name it and carry ITS value."""
    env = {"PI_MODEL": "M-config", "PI_PROVIDER": "P-catalog"}

    record = binding_record(env, _binding(), late_layers=[("config_provider_env", {"PI_MODEL": "M-config"})])

    assert record["resolved_model"] == "M-config"
    assert record["model_source"] == "config_provider_env"
    assert record["provider_source"] == "catalog"


def test_record_names_the_last_late_layer_that_set_the_key():
    env = {"PI_MODEL": "M-config"}
    late = [
        ("run_provider_env", {"PI_MODEL": "M-run"}),
        ("config_provider_env", {"PI_MODEL": "M-config"}),
    ]

    record = binding_record(env, _binding(), late_layers=late)

    assert record["model_source"] == "config_provider_env"


def test_record_carries_none_when_the_final_env_has_no_model():
    record = binding_record({}, ModelBinding({}, None, None, "unset", "unset"))

    assert record["resolved_model"] is None
    assert record["model_source"] == "unset"


def test_record_has_exactly_the_four_declared_keys():
    """run_steps.metadata is read by operators; the shape is the contract."""
    record = binding_record({"PI_MODEL": "M"}, _binding())

    assert set(record) == {"resolved_model", "resolved_provider", "model_source", "provider_source"}


def test_unknown_late_layer_label_raises_instead_of_lying():
    """A typo'd source label must fail loudly, not land verbatim in
    run_steps.metadata as an undeclared value an operator can't interpret."""
    import pytest

    env = {"PI_MODEL": "M-secret"}
    late = [("nod_secret_env", {"PI_MODEL": "M-secret"})]  # typo

    with pytest.raises(ValueError, match="nod_secret_env"):
        binding_record(env, _binding(), late_layers=late)
