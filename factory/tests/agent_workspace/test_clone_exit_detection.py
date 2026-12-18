"""A clone that already died must be reported at once, not after the timeout.

A live run printed `Authentication failed` immediately yet waited the full
120s for a sentinel that could never appear, then blamed a timeout.
"""
from unittest.mock import patch

import pytest

from factory.agent_workspace import docker as d

AUTH_FAILURE = (
    "remote: Invalid username or token.\n"
    "fatal: Authentication failed for 'https://github.com/o/r.git/'"
)


def _wait():
    return d._wait_for_clone("cid", "proj", "compose.yml", "/nonexistent-run-dir", None)


def test_a_clone_that_exited_raises_with_gits_own_output_without_waiting():
    sleeps = []
    with patch.object(d, "_sentinel_exists_in_container", return_value=False), \
         patch.object(d, "_container_has_exited", return_value=True), \
         patch.object(d, "_container_output_tail", return_value=AUTH_FAILURE), \
         patch.object(d, "_compose_down") as down, \
         patch.object(d.time, "sleep", side_effect=sleeps.append):
        with pytest.raises(RuntimeError, match="Authentication failed") as caught:
            _wait()

    assert "git clone failed" in str(caught.value)
    assert "timed out" not in str(caught.value)
    assert sleeps == [], "must not wait once git has exited"
    down.assert_called_once()


def test_the_raised_failure_never_carries_a_live_token():
    leaky = "fatal: unable to access 'https://x-access-token:ghp_SECRET123@github.com/o/r.git/'"
    with patch.object(d, "_sentinel_exists_in_container", return_value=False), \
         patch.object(d, "_container_has_exited", return_value=True), \
         patch.object(d, "_compose_down"), \
         patch.object(d, "_container_output_tail", wraps=None, return_value=d._redact_credentials(leaky)):
        with pytest.raises(RuntimeError) as caught:
            _wait()

    assert "ghp_SECRET123" not in str(caught.value)


def test_a_genuinely_hung_clone_still_times_out():
    clock = iter([0, 0, 10_000, 10_000])
    with patch.object(d, "_sentinel_exists_in_container", return_value=False), \
         patch.object(d, "_container_has_exited", return_value=False), \
         patch.object(d, "_container_output_tail", return_value="Cloning ..."), \
         patch.object(d, "_compose_down"), \
         patch.object(d.time, "monotonic", side_effect=lambda: next(clock)), \
         patch.object(d.time, "sleep"), patch.object(d, "_stream_container_logs", return_value=0):
        with pytest.raises(RuntimeError, match="Clone timed out"):
            _wait()
