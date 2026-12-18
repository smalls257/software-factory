"""Model-binding precedence, stated once instead of inferred from dict order.

Today the rule lives in the argument order of a dict literal in build_role_env.
These tests pin each layer so a reordering is a test failure rather than a
silent change of which model a role runs on.
"""
from factory.result import Ok
from factory.nodes._shared import resolve_model_binding


class _State(dict):
    """FactoryState is dict-like for these reads; _shared.py probes .get first."""


def test_catalog_beats_agent_profile(monkeypatch):
    monkeypatch.setattr(
        "factory.nodes._shared.agent_env_overrides",
        lambda role: Ok({"PI_MODEL": "M-profile", "PI_PROVIDER": "P-profile"}),
    )
    state = _State(catalog_model="M-catalog", catalog_provider_id="P-catalog")

    binding = resolve_model_binding("coder", state, provider_env={})

    assert binding.env["PI_MODEL"] == "M-catalog"
    assert binding.env["PI_PROVIDER"] == "P-catalog"


def test_agent_profile_beats_orchestrator_provider_env(monkeypatch):
    monkeypatch.setattr(
        "factory.nodes._shared.agent_env_overrides",
        lambda role: Ok({"PI_MODEL": "M-profile"}),
    )
    state = _State()

    binding = resolve_model_binding("coder", state, provider_env={"PI_MODEL": "M-orchestrator"})

    assert binding.env["PI_MODEL"] == "M-profile"


def test_orchestrator_provider_env_survives_when_nothing_overrides_it(monkeypatch):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))
    state = _State()

    binding = resolve_model_binding("coder", state, provider_env={"PI_MODEL": "M-orchestrator"})

    assert binding.env["PI_MODEL"] == "M-orchestrator"


def test_an_empty_catalog_value_does_not_erase_the_profile(monkeypatch):
    """catalog_env_overrides omits absent keys rather than writing empty strings.
    If it ever started writing '', a role with no catalog model would silently
    lose its profile model and fail require_model_config at run time."""
    monkeypatch.setattr(
        "factory.nodes._shared.agent_env_overrides",
        lambda role: Ok({"PI_MODEL": "M-profile"}),
    )
    state = _State(catalog_model=None, catalog_provider_id=None)

    binding = resolve_model_binding("coder", state, provider_env={})

    assert binding.env["PI_MODEL"] == "M-profile"


def test_binding_labels_catalog_as_the_winning_source(monkeypatch):
    monkeypatch.setattr(
        "factory.nodes._shared.agent_env_overrides",
        lambda role: Ok({"PI_MODEL": "M-profile", "PI_PROVIDER": "P-profile"}),
    )
    state = _State(catalog_model="M-catalog", catalog_provider_id="P-catalog")

    binding = resolve_model_binding("coder", state, provider_env={})

    assert binding.model == "M-catalog"
    assert binding.model_source == "catalog"
    assert binding.provider_source == "catalog"


def test_binding_labels_agent_profile_when_catalog_is_silent(monkeypatch):
    monkeypatch.setattr(
        "factory.nodes._shared.agent_env_overrides",
        lambda role: Ok({"PI_MODEL": "M-profile"}),
    )
    state = _State()

    binding = resolve_model_binding("coder", state, provider_env={"PI_MODEL": "M-orchestrator"})

    assert binding.model == "M-profile"
    assert binding.model_source == "agent_profile"


def test_binding_labels_run_provider_env_when_it_is_the_only_source(monkeypatch):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))
    state = _State()

    binding = resolve_model_binding("coder", state, provider_env={"PI_MODEL": "M-orchestrator"})

    assert binding.model == "M-orchestrator"
    assert binding.model_source == "run_provider_env"


def test_binding_reports_unset_when_no_layer_supplies_a_model(monkeypatch):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))

    binding = resolve_model_binding("coder", _State(), provider_env={})

    assert binding.model is None
    assert binding.model_source == "unset"


def test_model_and_provider_sources_are_labelled_independently(monkeypatch):
    """A catalog that names a model but no provider must not claim the provider."""
    monkeypatch.setattr(
        "factory.nodes._shared.agent_env_overrides",
        lambda role: Ok({"PI_MODEL": "M-profile", "PI_PROVIDER": "P-profile"}),
    )
    state = _State(catalog_model="M-catalog")

    binding = resolve_model_binding("coder", state, provider_env={})

    assert binding.model_source == "catalog"
    assert binding.provider_source == "agent_profile"
