"""Tests for the convergence() builder in factory_sdk.dsl.phase.

Validates the SP5 shape: convergence takes metric (str), threshold (float > 0),
and optional window (int >= 1, default 3). Rejects invalid threshold/window values.
"""

import pytest

from factory_sdk.dsl.phase import convergence


def test_convergence_well_formed():
    assert convergence(metric="no_new_work", threshold=1.0, window=2) == {
        "metric": "no_new_work",
        "threshold": 1.0,
        "window": 2,
    }


def test_convergence_default_window():
    result = convergence(metric="no_new_work", threshold=1.0)
    assert result["window"] == 3


def test_convergence_zero_window_rejected():
    with pytest.raises(ValueError, match=r"window must be >= 1"):
        convergence(metric="no_new_work", threshold=1.0, window=0)


def test_convergence_negative_window_rejected():
    with pytest.raises(ValueError, match=r"window must be >= 1"):
        convergence(metric="no_new_work", threshold=1.0, window=-1)


def test_convergence_zero_threshold_rejected():
    with pytest.raises(ValueError, match=r"threshold must be > 0"):
        convergence(metric="no_new_work", threshold=0.0)


def test_convergence_negative_threshold_rejected():
    with pytest.raises(ValueError, match=r"threshold must be > 0"):
        convergence(metric="no_new_work", threshold=-1.5)
