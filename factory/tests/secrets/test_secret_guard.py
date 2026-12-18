"""Violation prevented: Silent Fallback — a literal "secret://x" must never reach a process as if it were the key."""
import pytest

from factory.agent_workspace import dispatcher
from factory.agent_workspace._secret_guard import UnresolvedSecretError, refuse_unresolved


def test_resolved_env_passes():
    refuse_unresolved({"MODEL_API_KEY": "real", "N": 3})


def test_dispatcher_refuses_unresolved_ref_naming_the_key():
    with pytest.raises(UnresolvedSecretError, match="X"):
        dispatcher.open_interactive_process("sid", ["true"], {"X": "secret://a"})


def test_interactive_argv_and_create_sandbox_refuse_too():
    with pytest.raises(UnresolvedSecretError):
        dispatcher.interactive_argv("sid", ["true"], {"Y": "secret://a"})
    with pytest.raises(UnresolvedSecretError):
        dispatcher.create_sandbox("u", "b", {"Z": "secret://a"})
