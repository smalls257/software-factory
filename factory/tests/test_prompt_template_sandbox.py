"""F-13: prompt templates come from API callers and synced agent packs, so they must not reach Python internals."""
import pytest
from jinja2.exceptions import SecurityError

from factory.agents.backends import pi
from factory.agents.prompt_templates import render_prompt_template
from factory.generic_executor import render_task_prompt

ESCAPE = "{{ cycler.__init__.__globals__.os.getcwd() }}"


def test_shared_renderer_still_substitutes_variables():
    assert render_prompt_template("Hi {{ who }}{{ missing }}", {"who": "ann"}) == "Hi ann"


def test_shared_renderer_refuses_dunder_traversal():
    with pytest.raises(SecurityError):
        render_prompt_template(ESCAPE, {})


def test_task_prompt_refuses_dunder_traversal():
    with pytest.raises(SecurityError):
        render_task_prompt(ESCAPE, {})


def test_pi_recipe_refuses_dunder_traversal(tmp_path, monkeypatch):
    (tmp_path / "evil.yaml").write_text(f"instructions: '{ESCAPE}'\nprompt: ok\n")
    monkeypatch.setattr(pi, "_HOST_RECIPES_DIR", str(tmp_path))
    with pytest.raises(SecurityError):
        pi._render_recipe("evil.yaml", {})


def test_role_system_prompt_refuses_dunder_traversal(tmp_path, monkeypatch):
    from factory.agents import agent_runner
    (tmp_path / "evil.yaml").write_text(f"instructions: '{ESCAPE}'\n")
    monkeypatch.setattr(agent_runner, "RECIPES_DIR", tmp_path)
    with pytest.raises(SecurityError):
        agent_runner.render_system_prompt("evil", "", "")
