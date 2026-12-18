"""DSL contract: gate.agent_signals_done(signal=...) requires a signal name.

The walker matches a signal by (signal_name, phase_name) so the DSL must force
the author to declare which signal a phase waits on. Zero-arg calls used to
silently produce an empty params dict — that's a Leaky Narrative.
"""

import pytest

from factory_sdk.dsl.phase_signals import REQUIREMENTS_COMPLETE
from factory_sdk.dsl.phase import gate


def test_agent_signals_done_requires_signal_kwarg():
    with pytest.raises(TypeError):
        gate.agent_signals_done()  # missing required arg


def test_agent_signals_done_emits_params_signal():
    result = gate.agent_signals_done(signal=REQUIREMENTS_COMPLETE)
    assert result == {
        "type": "agent_signals_done",
        "params": {"signal": "requirements_complete"},
    }
