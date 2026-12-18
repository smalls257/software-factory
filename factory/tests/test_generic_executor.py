from factory.generic_executor import render_task_prompt


def test_render_task_prompt_substitutes_state_fields():
    template = "Implement: {{ task }} in {{ workspace }}"
    state = {"task": "Add login endpoint", "workspace": "/tmp/repo"}
    result = render_task_prompt(template, state)
    assert result == "Implement: Add login endpoint in /tmp/repo"


def test_render_task_prompt_handles_conditionals():
    template = """Do: {{ task }}
{% if retry_message %}
CORRECTION: {{ retry_message }}
{% endif %}"""
    state = {"task": "Add login", "retry_message": "Missing validation"}
    result = render_task_prompt(template, state)
    assert "CORRECTION: Missing validation" in result


def test_render_task_prompt_omits_false_conditionals():
    template = """Do: {{ task }}
{% if retry_message %}
CORRECTION: {{ retry_message }}
{% endif %}"""
    state = {"task": "Add login"}
    result = render_task_prompt(template, state)
    assert "CORRECTION" not in result
