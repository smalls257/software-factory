"""Which sandbox modes are handed an egress allow-list.

Only Docker can enforce one. Local mode refuses to be given one (it would be
silently ignored), and a run explicitly submitted as local is the operator's
choice to run without egress control — so local gets none, and the worker says
so in the log instead of failing every local run.
"""

from __future__ import annotations

import logging

from factory.pipeline_setup import sandbox_egress_allowlist

PROVIDER_ENV = {"PI_BASE_URL": "http://model-host.lan:8080/v1"}


def test_docker_mode_gets_the_provider_host():
    assert "model-host.lan:8080" in sandbox_egress_allowlist("docker", PROVIDER_ENV, None)


def test_codespaces_mode_still_gets_one_so_its_own_opt_in_guard_applies():
    assert sandbox_egress_allowlist("codespaces", PROVIDER_ENV, None)


def test_local_mode_gets_none_and_warns_that_egress_is_unrestricted(caplog):
    with caplog.at_level(logging.WARNING, logger="factory.sandbox_mode_selection"):
        assert sandbox_egress_allowlist("local", PROVIDER_ENV, None) is None
    assert "egress" in caplog.text and "local" in caplog.text
