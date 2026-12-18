"""A stack lists and labels only the sandboxes it started itself."""
from __future__ import annotations

import pytest
import yaml

from factory.agent_workspace import docker as sandbox_docker
from factory.agent_workspace.stack_owner import (
    STACK_LABEL,
    current_stack_role,
    owned_sandbox_filters,
)


@pytest.fixture(autouse=True)
def _no_inherited_role(monkeypatch):
    monkeypatch.delenv("FACTORY_STACK_ROLE", raising=False)


def test_role_defaults_to_live_when_unset():
    assert current_stack_role() == "live"


def test_empty_role_counts_as_unset(monkeypatch):
    monkeypatch.setenv("FACTORY_STACK_ROLE", "  ")
    assert current_stack_role() == "live"


def test_listing_filters_on_sandbox_label_and_this_stacks_owner(monkeypatch):
    monkeypatch.setenv("FACTORY_STACK_ROLE", "e2e")
    assert owned_sandbox_filters() == [
        "--filter", "label=factory.sandbox=true",
        "--filter", f"label={STACK_LABEL}=e2e",
    ]


def _rendered_sandbox_labels(tmp_path) -> dict:
    path = sandbox_docker._write_compose_file(str(tmp_path), "img:latest", {}, run_id="r1")
    with open(path) as handle:
        return yaml.safe_load(handle)["services"]["sandbox"]["labels"]


def test_compose_template_writes_the_e2e_owner(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_STACK_ROLE", "e2e")
    assert _rendered_sandbox_labels(tmp_path)["factory.stack"] == "e2e"


@pytest.mark.parametrize("value", [None, ""])
def test_compose_template_writes_live_when_role_unset_or_empty(tmp_path, monkeypatch, value):
    if value is not None:
        monkeypatch.setenv("FACTORY_STACK_ROLE", value)
    assert _rendered_sandbox_labels(tmp_path)["factory.stack"] == "live"
