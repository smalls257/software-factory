"""A small valid starter kit written into a temp folder, plus in-memory repositories."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def _write_json(path: Path, payload: dict) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()
    path.write_bytes(data)
    return data


def _lock(kit: Path, kind: str, name: str, version: int, data: bytes) -> None:
    _write_json(kit / ".locks" / kind / f"{name}.json", {str(version): hashlib.sha256(data).hexdigest()})


def agent_payload(name: str, version: int = 1) -> dict:
    return {"name": name, "version": version, "title": name, "description": f"{name} agent",
            "prompt": {"system": "You help.", "task_template": "Do {task}."},
            "skills": {"names": ["review"]}, "execution_environment": {"unix_user": "agent-coder"}}


def loop_payload(name: str, children: list[str] | None = None, version: int = 1, observer: bool = False) -> dict:
    nodes = ["agent:coder@1", *[f"loop:{child}@1" for child in children or []]]
    payload = {"name": name, "version": version, "title": name.title(),
               "graph": {"entry_node": "coder", "nodes": nodes, "edges": []}}
    return {**payload, "execution_mode": "observer"} if observer else payload


def write_agent(kit: Path, name: str, version: int = 1) -> None:
    _lock(kit, "agent", name, version, _write_json(kit / "agents" / f"{name}.json", agent_payload(name, version)))


def write_loop(kit: Path, payload: dict) -> None:
    data = _write_json(kit / "loops" / f"{payload['name']}.json", payload)
    _lock(kit, "loop", payload["name"], payload["version"], data)


def write_skill(kit: Path, name: str, version: int = 1, body: str = "Review well.") -> Path:
    path = kit / "skills" / name / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\nversion: {version}\ndescription: Reviews\n---\n{body}\n")
    return path


def write_prompt(kit: Path, name: str, version: int = 1, body: str = "Hello {name}") -> Path:
    path = kit / "prompts" / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\nversion: {version}\n---\n{body}\n")
    return path


def lock_file(kit: Path, kind: str, name: str, version: int, path: Path) -> None:
    _lock(kit, kind, name, version, path.read_bytes())


def write_kit(kit: Path, requires_actions: dict[str, int] | None = None, prefix: str = "") -> Path:
    """`prefix` keeps agent, skill and prompt names clear of rows in a shared test database."""
    kit.mkdir(parents=True, exist_ok=True)
    _write_json(kit / "kit.json", {"name": "fixture-kit", "version": "0.1.0", "namespace": "local",
                                   "requires_actions": requires_actions or {}})
    write_agent(kit, f"{prefix}coder")
    write_agent(kit, f"{prefix}reviewer")
    write_loop(kit, loop_payload("parent", children=["child"]))
    write_loop(kit, loop_payload("child", observer=True))
    write_skill(kit, f"{prefix}review")
    write_prompt(kit, f"{prefix}greet")
    write_loop(kit / "examples", loop_payload("never_synced"))
    return kit


class FakeRegistry:
    """Loop repository: stores what it receives, optionally failing for chosen names."""

    def __init__(self, fail_on: dict[str, Exception] | None = None) -> None:
        self.received: list = []
        self._fail_on = fail_on or {}

    async def publish_loop_version(self, definition: dict) -> dict:
        if definition["name"] in self._fail_on:
            raise self._fail_on[definition["name"]]
        self.received.append(definition)
        return definition

    def names(self) -> list[str]:
        return [item["name"] for item in self.received]


class FakeAgentRepo:
    """Same contract as the Postgres repository: upsert replaces the whole row at (name, version)."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, int], dict] = {}
        self.upserts: list[dict] = []

    async def get_agent_definition(self, name: str, namespace: str = "local", version: int | None = None):
        versions = sorted(v for n, v in self.rows if n == name and (version is None or v == version))
        return dict(self.rows[(name, versions[-1])]) if versions else None

    async def reseed_kit_agent(self, definition: dict) -> None:
        self.upserts.append(definition)
        self.rows[(definition["name"], definition["version"])] = dict(definition)

    def names(self) -> list[str]:
        return sorted({name for name, _ in self.rows})


class FakeNamedRepo:
    """Skills and prompts: one row per name, upsert overwrites and reactivates, like the real tables."""

    def __init__(self) -> None:
        self.rows: dict[str, object] = {}
        self.upserts: list = []

    async def get_by_name(self, name: str, namespace: str = "local"):
        return self.rows.get(name)

    async def upsert_from_source(self, item):
        self.upserts.append(item)
        self.rows[item.name] = item.model_copy(update={"is_active": True})
        return item

    def names(self) -> list[str]:
        return sorted(self.rows)
