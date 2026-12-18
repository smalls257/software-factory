"""The test session must never arm a real Langfuse client.

Loading factory/.env (factory.temporal_worker.main() does it; it used to
happen at import) copies its real Langfuse credentials, pointing at the dev
stack, into os.environ. Any later get_client() then builds a live exporter
that flushes spans to a server that is not running and prints a
connection-refused traceback at interpreter exit.
"""

from __future__ import annotations

import os

from factory import observability


def test_importing_the_worker_cannot_arm_a_real_langfuse_client():
    import factory.worker_loop  # noqa: F401 -- the side-effecting import under test

    observability.reset_client()
    try:
        assert observability.get_client() is None
    finally:
        observability.reset_client()


def test_langfuse_credentials_are_pinned_empty_for_the_session():
    assert os.environ.get("LANGFUSE_PUBLIC_KEY") == ""
    assert os.environ.get("LANGFUSE_SECRET_KEY") == ""
