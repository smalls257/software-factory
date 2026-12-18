"""Agent sources (frontmatter + prompt markdown) to the agent JSON the platform loads.

Prompts are a shared base plus a short delta so stack coders do not become diverging
copies of one rule set."""
from __future__ import annotations

from pathlib import Path

import yaml

TASK_MARKER = "<!-- task -->"
UNIX_USERS = frozenset({"agent-coder", "agent-reviewer", "agent-test-writer", "agent-intake"})
REQUIRED_KEYS = ("name", "version", "title", "description", "unix_user")
DEFAULTS = {"readonly": False, "max_retries": 1, "pi_tools": [], "pi_extension": None,
            "output_file": None, "submit_tool": None, "skills": [], "params": []}


def split_source(path: Path) -> tuple[dict, str, str | None]:
    """Frontmatter, system text, and task template (None when the file has no task part)."""
    text = path.read_text(encoding="utf-8")
    _, front, body = text.split("---\n", 2) if text.startswith("---\n") else ("", "", text)
    system, marker, task = body.partition(TASK_MARKER)
    return yaml.safe_load(front) or {}, system.strip(), task.strip() if marker else None


def load_base(meta: dict, base_dir: Path) -> tuple[dict, str, str | None]:
    if not meta.get("extends"):
        return {}, "", None
    return split_source(base_dir / f"{meta['extends']}.md")


def merged_params(base_meta: dict, meta: dict) -> list[dict]:
    """The base's params first; a same-key param in the agent replaces the base's."""
    by_key = {param["key"]: param for param in [*base_meta.get("params", []), *meta.get("params", [])]}
    return list(by_key.values())


def merged_prompt(base: tuple[dict, str, str | None], system: str, task: str | None) -> dict:
    _, base_system, base_task = base
    joined = "\n\n".join(part for part in (base_system, system) if part)
    return {"system": joined + "\n", "task_template": (task if task is not None else base_task or "") + "\n"}


def validate_meta(meta: dict, source_path: Path) -> None:
    missing = [key for key in REQUIRED_KEYS if key not in meta]
    if missing:
        raise ValueError(f"{source_path.name}: missing frontmatter keys {missing}")
    if meta["unix_user"] not in UNIX_USERS:
        raise ValueError(f"{source_path.name}: unknown unix_user {meta['unix_user']!r}; use one of {sorted(UNIX_USERS)}")


def readonly_paths(value: object) -> list[str]:
    """Folders the agent may not change. A bare string would be split into letters and guard nothing."""
    if value is False:
        return []
    if not isinstance(value, list) or not all(isinstance(path, str) and path for path in value):
        raise ValueError(f"readonly must be false or a list of folders, got {value!r}")
    return value


def output_contract(meta: dict) -> dict:
    """The submit tool and file, plus the report's field schema when the source declares one.

    The schema is what makes a field mandatory: the platform refuses a report that lacks a required field.
    """
    contract = {"output_file": meta["output_file"], "submit_tool": meta["submit_tool"]}
    return {**contract, "schema": meta["output_schema"]} if meta.get("output_schema") else contract


def build_agent(source_path: Path, base_dir: Path) -> dict:
    meta, system, task = split_source(source_path)
    validate_meta(meta, source_path)
    base = load_base(meta, base_dir)
    meta = {**DEFAULTS, **meta, "params": merged_params(base[0], meta)}
    return {
        "name": meta["name"], "version": meta["version"], "title": meta["title"],
        "description": meta["description"], "params": meta["params"],
        "prompt": merged_prompt(base, system, task),
        "skills": {"pi_tools": meta["pi_tools"], "pi_extension": meta["pi_extension"], "names": meta["skills"]},
        "output_contract": output_contract(meta),
        "execution_environment": {"unix_user": meta["unix_user"], "readonly": readonly_paths(meta["readonly"]),
                                  "max_retries": meta["max_retries"]},
    }
