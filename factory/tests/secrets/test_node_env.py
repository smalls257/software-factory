"""Violation prevented: Leaky Narrative — a declared platform name must not mint an unscoped token."""
import pytest

from factory.secrets.node_env import _declares_worker_secret


@pytest.mark.parametrize("name", ["GITHUB_TOKEN", "github_token", "Github_Token"])
def test_platform_secret_is_never_delivered_from_the_store_whatever_its_case(name):
    assert _declares_worker_secret({"name": name}) is False


def test_an_ordinary_declared_secret_is_delivered():
    assert _declares_worker_secret({"name": "SSH_DEPLOY_KEY"}) is True
