"""Violation prevented: Leaky Narrative — run_cycles.state_json must never carry provider env, even as refs."""
from factory.cycle_checkpoint import serializable_state
from factory.state import FactoryState


def test_checkpoint_drops_provider_env():
    state = FactoryState(task="t", provider_env={"MODEL_API_KEY": "secret://model_api_key"})
    dumped = serializable_state(state)
    assert "provider_env" not in dumped and "MODEL_API_KEY" not in str(dumped)
