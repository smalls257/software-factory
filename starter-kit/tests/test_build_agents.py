import json
from pathlib import Path

import pytest

from kit_build.agents import build_agent, readonly_paths

KIT_DIR = Path(__file__).resolve().parents[1]
BUILT_KEYS = {"name", "version", "title", "description", "prompt", "params", "skills",
              "output_contract", "execution_environment"}


def write_agent(root: Path, *, unix_user: str = "agent-coder", delta: str = "Delta text.") -> Path:
    (root / "_base").mkdir(parents=True, exist_ok=True)
    (root / "_base" / "b.md").write_text("---\nparams:\n  - {key: task, input_type: string, requirement: required, description: d}\n---\nBase text.\n<!-- task -->\nBase task {{ task }}\n")
    source = root / "a.md"
    source.write_text(f"---\nname: a\nversion: 1\ntitle: A\ndescription: d\nextends: _base/b\nunix_user: {unix_user}\n---\n{delta}\n")
    return source


def test_extends_puts_base_text_before_the_delta(tmp_path):
    built = build_agent(write_agent(tmp_path), tmp_path)
    system = built["prompt"]["system"]
    assert system.index("Base text.") < system.index("Delta text.")
    assert built["prompt"]["task_template"] == "Base task {{ task }}\n"
    assert [p["key"] for p in built["params"]] == ["task"]


def test_built_agent_has_exactly_the_contract_keys(tmp_path):
    built = build_agent(write_agent(tmp_path), tmp_path)
    assert set(built) == BUILT_KEYS
    assert "model_binding" not in built


def test_unknown_unix_user_raises(tmp_path):
    with pytest.raises(ValueError, match="unknown unix_user"):
        build_agent(write_agent(tmp_path, unix_user="root"), tmp_path)


@pytest.mark.parametrize("name", ["coder", "test_writer"])
def test_retry_agents_render_the_previous_check_result(name):
    built = json.loads((KIT_DIR / "agents" / f"{name}.json").read_text())
    template = built["prompt"]["task_template"]
    assert "Result of the previous check (fix exactly this, if any):" in template
    assert "{{ feedback_reason" in template


def test_task_template_reads_sensibly_when_feedback_is_empty():
    from factory.generic_executor import render_task_prompt
    built = json.loads((KIT_DIR / "agents" / "coder.json").read_text())
    rendered = render_task_prompt(built["prompt"]["task_template"], {"workspace": "/w", "task": "t"})
    assert "None. This is the first attempt." in rendered


def test_no_vendor_or_model_names_in_built_agents():
    for path in (KIT_DIR / "agents").glob("*.json"):
        text = path.read_text().lower()
        assert not any(word in text for word in ("claude", "anthropic", "openai", "qwen", "gpt", "llama"))


@pytest.mark.parametrize("name, guarded", [("coder", ["@test-files"]), ("test_writer", ["@all-but-test-files"])])
def test_writing_agents_cannot_change_the_other_ones_files(name, guarded):
    built = json.loads((KIT_DIR / "agents" / f"{name}.json").read_text())
    assert built["execution_environment"]["readonly"] == guarded


@pytest.mark.parametrize("value", ["tests/", True, [""], [1]])
def test_readonly_rejects_values_that_would_guard_nothing(value):
    with pytest.raises(ValueError, match="readonly"):
        readonly_paths(value)


@pytest.mark.parametrize("path", sorted((KIT_DIR / "agents").glob("*.json")), ids=lambda path: path.stem)
def test_every_built_readonly_entry_is_one_the_platform_understands(path):
    from factory.locked_paths import readonly_paths as platform_readonly_paths

    built = json.loads(path.read_text())
    platform_readonly_paths(built["execution_environment"]["readonly"])
