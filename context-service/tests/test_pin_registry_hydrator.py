"""Unit tests for pin_registry_hydrator, pin_repository hydration, and agents/*.json Git sync."""

from __future__ import annotations

import json
import os
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from src.git_sync import sync_artifact_source
from src.git_sync_parsers import parse_repository
from src.implementations.pin_registry_hydrator import ArtifactNotResolvable, hydrate_closure_artifacts
from src.implementations.pin_repository import PostgresPinRepository
from src.models.artifact_models import ArtifactSource
from tests.test_git_registry import (
    FakeArtifactSourceRepository,
    FakeLoopRepository,
    FakePluginRepository,
    FakePromptRepository,
    FakeSkillRepository,
)
from tests.test_mcp_server_repository import FakeMcpServerRepository


class FakeHydratorConn:
    """In-memory asyncpg-shaped connection supporting transactions and artifact SQL queries."""

    def __init__(
        self,
        *,
        skills: list[dict] | None = None,
        prompts: list[dict] | None = None,
        plugins: list[dict] | None = None,
        mcp_servers: list[dict] | None = None,
        missing_tables: set[str] | None = None,
        mcp_tools: list[tuple[str, str]] | None = None,
    ) -> None:
        self.mcp_tools = mcp_tools or []
        self.skills = skills or []
        self.prompts = prompts or []
        self.plugins = plugins or []
        self.mcp_servers = mcp_servers or []
        self.missing_tables = missing_tables or set()

    @asynccontextmanager
    async def transaction(self):
        yield

    async def fetch(self, sql: str, *params):
        if "FROM tools" in sql:
            wanted = set(params[0])
            return [{"ref": f"{server}/{tool}"} for server, tool in self.mcp_tools if f"{server}/{tool}" in wanted]
        if "FROM skills" in sql:
            return self._filter_ns("skills", self.skills, sql, params, active_col="is_active")
        if "FROM prompts" in sql:
            return self._filter_ns("prompts", self.prompts, sql, params, active_col="is_active")
        if "FROM plugins" in sql:
            return self._filter_ns("plugins", self.plugins, sql, params, active_col="enabled")
        if "FROM mcp_servers" in sql:
            if "mcp_servers" in self.missing_tables:
                raise asyncpg.UndefinedTableError('relation "mcp_servers" does not exist')
            rows = [r for r in self.mcp_servers if r.get("is_active", True)]
            if "name = ANY" in sql:
                names = set(params[0])
                rows = [r for r in rows if r["name"] in names]
            return sorted(rows, key=lambda r: r["name"])
        raise AssertionError(f"Unexpected SQL in test: {sql}")

    def _filter_ns(self, table: str, data: list[dict], sql: str, params: tuple, *, active_col: str) -> list[dict]:
        if table in self.missing_tables:
            raise asyncpg.UndefinedTableError(f'relation "{table}" does not exist')
        namespace = params[0]
        rows = [r for r in data if r.get("namespace", "local") == namespace and r.get(active_col, True)]
        if "name = ANY" in sql:
            names = set(params[1])
            rows = [r for r in rows if r["name"] in names]
        return sorted(rows, key=lambda r: r["name"])


def _sample_conn() -> FakeHydratorConn:
    return FakeHydratorConn(
        skills=[
            {"namespace": "local", "name": "triage", "version": 2, "description": "Triage", "instructions": "Inspect logs.", "tools": json.dumps(["grep"]), "is_active": True},
            {"namespace": "local", "name": "disabled-sk", "version": 1, "description": "Off", "instructions": "No", "tools": "[]", "is_active": False},
            {"namespace": "other", "name": "triage", "version": 9, "description": "Wrong NS", "instructions": "No", "tools": "[]", "is_active": True},
        ],
        prompts=[
            {"namespace": "local", "name": "ops/triage", "version": 1, "description": "Ops prompt", "template": "Check {{svc}}", "is_active": True},
        ],
        plugins=[
            {"namespace": "local", "name": "aws-ops", "version": "1.0.0", "kind": "git_bundle", "description": "AWS Ops", "manifest": {"commands": ["status"]}, "enabled": True},
            {"namespace": "local", "name": "off-plug", "version": "1.0.0", "kind": "git_bundle", "description": "Disabled", "manifest": {}, "enabled": False},
        ],
        mcp_servers=[
            {"name": "fs", "description": "FS", "transport": "stdio", "command": "npx", "args": ["-y", "fs-mcp"], "env_vars": {"ROOT": "/ws"}, "url": None, "headers": {}, "is_active": True},
            {"name": "dead-mcp", "description": "Off", "transport": "stdio", "command": "x", "args": [], "env_vars": {}, "url": None, "headers": {}, "is_active": False},
        ],
    )


@pytest.mark.asyncio
async def test_hydrate_attaches_active_artifacts_for_referenced_agent_node():
    closure = {
        "entry_node": "triage_agent",
        "nodes": [{
            "id": "triage_agent", "kind": "agent", "name": "triage_agent", "version": 1,
            "config": {
                "skills": ["triage@2"],
                "prompts": ["ops/triage"],
                "plugins": ["aws-ops"],
                "mcp_servers": ["fs"],
            },
        }],
        "edges": [],
    }

    hydrated = await hydrate_closure_artifacts(_sample_conn(), "local", closure)

    resolved = hydrated["nodes"][0]["config"]["resolved_artifacts"]
    assert [s["name"] for s in resolved["skills_docs"]] == ["triage"]
    assert resolved["skills_docs"][0]["instructions"] == "Inspect logs."
    assert [p["name"] for p in resolved["prompts"]] == ["ops/triage"]
    assert [p["name"] for p in resolved["plugins"]] == ["aws-ops"]
    assert [m["name"] for m in resolved["mcp_servers"]] == ["fs"]


@pytest.mark.asyncio
async def test_hydrate_supports_nested_skills_selectors_and_explicit_namespace_defaults():
    closure = {
        "entry_node": "a1",
        "nodes": [
            {"id": "a1", "kind": "agent", "name": "a1", "version": 1, "config": {"skills": {"include_defaults": True}}},
            {"id": "a2", "kind": "agent", "name": "a2", "version": 1, "config": {"skills": {"pi_extension": "x.ts"}}},
        ],
        "edges": [],
    }

    hydrated = await hydrate_closure_artifacts(_sample_conn(), "local", closure)

    assert [s["name"] for s in hydrated["nodes"][0]["config"]["resolved_artifacts"]["skills_docs"]] == ["triage"]
    assert "resolved_artifacts" not in hydrated["nodes"][1]["config"]


@pytest.mark.asyncio
async def test_hydrate_propagates_execution_mode_and_recurses_nested_loops():
    closure = {
        "entry_node": "sub",
        "nodes": [{
            "id": "sub", "kind": "loop", "name": "sub", "version": 1, "config": {},
            "closure": {
                "entry_node": "obs",
                "nodes": [{"id": "obs", "kind": "agent", "name": "obs", "version": 1, "config": {"skills": {"names": ["triage"], "mcp_servers": ["fs"]}}}],
                "edges": [],
            },
        }],
        "edges": [],
    }

    hydrated = await hydrate_closure_artifacts(
        _sample_conn(), "local", closure, loop_version={"execution_mode": "observer"},
    )

    assert hydrated["execution_mode"] == "observer"
    nested_resolved = hydrated["nodes"][0]["closure"]["nodes"][0]["config"]["resolved_artifacts"]
    assert [s["name"] for s in nested_resolved["skills_docs"]] == ["triage"]
    assert [m["name"] for m in nested_resolved["mcp_servers"]] == ["fs"]


@pytest.mark.asyncio
async def test_hydrate_gracefully_skips_missing_tables_unless_required():
    closure = {
        "entry_node": "a1",
        "nodes": [{"id": "a1", "kind": "agent", "name": "a1", "version": 1, "config": {"skills": ["triage"]}}],
        "edges": [],
    }
    missing_conn = FakeHydratorConn(missing_tables={"skills", "prompts", "plugins", "mcp_servers"})

    unchanged = await hydrate_closure_artifacts(missing_conn, "local", closure, loop_version={"execution_mode": "observer"})
    assert unchanged["execution_mode"] == "observer"
    assert "resolved_artifacts" not in unchanged["nodes"][0]["config"]

    with pytest.raises(asyncpg.UndefinedTableError):
        await hydrate_closure_artifacts(missing_conn, "local", closure, require_artifacts=True)


@pytest.mark.asyncio
async def test_pin_repository_resolve_and_insert_persists_hydrated_artifacts_and_execution_mode():
    class FakePinTxConn(FakeHydratorConn):
        def __init__(self) -> None:
            super().__init__(
                skills=[{"namespace": "local", "name": "triage", "version": 1, "description": "D", "instructions": "Body", "tools": "[]", "is_active": True}],
            )
            self.inserted_closure: dict | None = None

        async def fetchrow(self, sql: str, *params):
            if "FROM providers" in sql:
                return {"id": "stub", "display_name": "Stub", "agent_provider": "fam", "base_url": None, "env_vars": "{}", "available_models": "[]", "engines": "{}", "is_active": True}
            if "FROM agents" in sql:
                return {"id": uuid4(), "namespace": "local", "name": "coder", "version": 1, "description": "", "prompt": json.dumps({"system": "Hi"}), "skills": json.dumps(["triage"]), "model_binding": json.dumps({"model": "m"}), "is_active": True}
            if "INSERT INTO pins" in sql:
                self.inserted_closure = json.loads(params[3])
                return {"id": uuid4()}
            return None

    conn = FakePinTxConn()
    repo = PostgresPinRepository(pool=None)  # type: ignore[arg-type]
    loop_version = {
        "id": uuid4(),
        "execution_mode": "observer",
        "graph": {"entry_node": "agent:coder@1", "nodes": ["agent:coder@1"], "edges": []},
        "params": [],
        "outputs": [],
        "repeat_config": None,
    }
    closure = await repo._resolve_within_transaction(conn, "local", loop_version, {})
    await repo._insert_or_return_existing(conn, "local", loop_version["id"], {}, closure, "hash-1")

    assert conn.inserted_closure is not None
    assert conn.inserted_closure["execution_mode"] == "observer"
    assert conn.inserted_closure["nodes"][0]["config"]["resolved_artifacts"]["skills_docs"][0]["name"] == "triage"


@pytest.mark.asyncio
async def test_pin_repository_preview_pin_uses_readonly_transaction_without_insert():
    from contextlib import asynccontextmanager

    tx_readonly_flags: list[bool] = []
    executed_sql: list[str] = []

    class FakePreviewConn(FakeHydratorConn):
        def __init__(self) -> None:
            super().__init__(
                skills=[{"namespace": "local", "name": "triage", "version": 1, "description": "D", "instructions": "Body", "tools": "[]", "is_active": True}],
            )

        @asynccontextmanager
        async def transaction(self, *, readonly: bool = False):
            tx_readonly_flags.append(readonly)
            yield

        async def fetchrow(self, sql: str, *params):
            executed_sql.append(sql)
            if "INSERT INTO pins" in sql:
                raise AssertionError("preview_pin must not insert into pins")
            if "FROM providers" in sql:
                return {"id": "stub", "display_name": "Stub", "agent_provider": "fam", "base_url": None, "env_vars": "{}", "available_models": "[]", "engines": "{}", "is_active": True}
            if "FROM agents" in sql:
                return {"id": uuid4(), "namespace": "local", "name": "coder", "version": 1, "description": "", "prompt": json.dumps({"system": "Hi"}), "skills": json.dumps(["triage"]), "model_binding": json.dumps({"model": "m"}), "is_active": True}
            return None

    class FakePool:
        def __init__(self, conn) -> None:
            self._conn = conn

        @asynccontextmanager
        async def acquire(self):
            yield self._conn

    repo = PostgresPinRepository(pool=FakePool(FakePreviewConn()))  # type: ignore[arg-type]
    loop_version = {
        "id": uuid4(),
        "name": "preview-loop",
        "version": 3,
        "execution_mode": "observer",
        "graph": {"entry_node": "agent:coder@1", "nodes": ["agent:coder@1"], "edges": []},
        "params": [],
        "outputs": ["pr_url"],
        "repeat_config": None,
    }
    preview = await repo.preview_pin(loop_version, "local", {"stack": "python"})

    assert tx_readonly_flags[0] is True
    assert not any("INSERT INTO pins" in sql for sql in executed_sql)
    assert preview["id"] == "00000000-0000-0000-0000-000000000000"
    assert preview["dry_run"] is True
    assert preview["namespace"] == "local"
    assert preview["loop"] == {"name": "preview-loop", "version": 3}
    assert preview["bound_params"] == {"stack": "python"}
    assert len(preview["content_hash"]) == 64
    assert preview["closure"]["execution_mode"] == "observer"
    assert preview["closure"]["outputs"] == ["pr_url"]


class FakeAgentDefinitionRepository:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str, int], dict] = {}

    async def upsert_agent_definition(self, definition: dict) -> None:
        self.items[(definition["namespace"], definition["name"], definition["version"])] = definition


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True,
        env={**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.com",
             "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@example.com"},
    )


def test_parse_repository_extracts_agents_json(tmp_path: Path):
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "observer.json").write_text(json.dumps({
        "name": "prod_observer", "version": 2, "description": "Read-only observer",
        "prompt": "Inspect prod metrics.", "model": "reasoning-small", "provider_id": "local-llama",
        "skills": ["prod-triage"], "mcp_servers": ["aws-cw"], "plugins": ["aws-ops"],
    }), encoding="utf-8")

    parsed = parse_repository(tmp_path, namespace="ops")

    assert len(parsed.agents) == 1
    agent = parsed.agents[0]
    assert agent.namespace == "ops"
    assert agent.name == "prod_observer"
    assert agent.version == 2
    assert agent.prompt == {"system": "Inspect prod metrics."}
    assert agent.model_binding == {"model": "reasoning-small", "provider_id": "local-llama"}
    assert agent.skills == {"names": ["prod-triage"], "mcp_servers": ["aws-cw"], "plugins": ["aws-ops"]}
    assert agent.derived_from == {"git_source_path": "agents/observer.json"}


@pytest.mark.asyncio
async def test_sync_artifact_source_upserts_agents_and_preserves_none_compat(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FACTORY_REGISTRY_CACHE_DIR", str(tmp_path / "cache"))
    bare = tmp_path / "bare.git"
    bare.mkdir()
    _git(bare, "init", "--bare", "--initial-branch=main")
    work = tmp_path / "work"
    _git(tmp_path, "clone", bare.as_uri(), str(work))
    (work / "agents").mkdir()
    (work / "agents" / "triage.json").write_text(json.dumps({"name": "triage_agent", "prompt": {"system": "Triage"}}), encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "add agent")
    _git(work, "push", "origin", "main")

    src_repo = FakeArtifactSourceRepository()
    src = await src_repo.create(ArtifactSource(name="agents-src", kind="git_repo", repo_url=bare.as_uri(), branch="main"))
    agent_repo = FakeAgentDefinitionRepository()

    out_with_repo = await sync_artifact_source(
        src, source_repo=src_repo, skill_repo=FakeSkillRepository(), prompt_repo=FakePromptRepository(),
        plugin_repo=FakePluginRepository(), mcp_server_repo=FakeMcpServerRepository(),
        loop_repo=FakeLoopRepository(), agent_def_repo=agent_repo,
    )
    assert out_with_repo.status == "ok"
    assert ("local", "triage_agent", 1) in agent_repo.items

    out_compat = await sync_artifact_source(
        src, source_repo=src_repo, skill_repo=FakeSkillRepository(), prompt_repo=FakePromptRepository(),
        plugin_repo=FakePluginRepository(),
    )
    assert out_compat.status == "ok"


@pytest.mark.asyncio
async def test_hydrate_raises_naming_a_requested_skill_that_does_not_exist():
    closure = {"entry_node": "a", "edges": [], "nodes": [{
        "id": "a", "kind": "agent", "name": "a", "version": 1, "config": {"skills": ["triage", "typo"]},
    }]}

    with pytest.raises(ArtifactNotResolvable) as caught:
        await hydrate_closure_artifacts(_sample_conn(), "local", closure)

    assert "typo" in str(caught.value) and caught.value.kind == "skills"


@pytest.mark.asyncio
async def test_hydrate_accepts_a_versioned_request_matched_by_its_bare_name():
    closure = {"entry_node": "a", "edges": [], "nodes": [{
        "id": "a", "kind": "agent", "name": "a", "version": 1, "config": {"skills": ["triage@2"]},
    }]}

    hydrated = await hydrate_closure_artifacts(_sample_conn(), "local", closure)

    assert hydrated["nodes"][0]["config"]["resolved_artifacts"]["skills_docs"][0]["name"] == "triage"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,name", [("skills", "disabled-sk"), ("plugins", "off-plug"), ("mcp_servers", "dead-mcp")])
async def test_hydrate_treats_a_deactivated_artifact_as_unresolved(kind, name):
    closure = {"entry_node": "a", "edges": [], "nodes": [{
        "id": "a", "kind": "agent", "name": "a", "version": 1, "config": {kind: [name]},
    }]}

    with pytest.raises(ArtifactNotResolvable, match=name):
        await hydrate_closure_artifacts(_sample_conn(), "local", closure)


@pytest.mark.asyncio
async def test_hydrate_emits_artifact_files_in_the_closure():
    files = [{"path": "SKILL.md", "content": "x"}, {"path": "scripts/run.sh", "content": "echo"}]
    conn = FakeHydratorConn(
        skills=[{"namespace": "local", "name": "deploy", "version": 1, "description": "", "instructions": "x", "tools": "[]", "files": json.dumps(files), "is_active": True}],
        plugins=[{"namespace": "local", "name": "bundle", "version": "1", "kind": "git_bundle", "description": "", "manifest": {}, "files": files[:1], "enabled": True}],
    )
    closure = {"nodes": [{"id": "a", "kind": "agent", "name": "a", "config": {"skills": {"names": ["deploy"], "plugins": ["bundle"]}}}]}

    resolved = (await hydrate_closure_artifacts(conn, "local", closure))["nodes"][0]["config"]["resolved_artifacts"]

    assert resolved["skills_docs"][0]["files"] == files
    assert resolved["plugins"][0]["files"] == files[:1]


@pytest.mark.asyncio
async def test_hydrate_gives_empty_files_to_a_row_that_predates_the_column():
    closure = {"nodes": [{"id": "a", "kind": "agent", "name": "a", "config": {"skills": ["triage"]}}]}

    resolved = (await hydrate_closure_artifacts(_sample_conn(), "local", closure))["nodes"][0]["config"]["resolved_artifacts"]

    assert resolved["skills_docs"][0]["files"] == []


def _agent_with_tools(tools: list[str]) -> dict:
    return {"nodes": [{"id": "a", "kind": "agent", "name": "coder", "config": {"skills": {"tools": tools}}}]}


@pytest.mark.asyncio
async def test_plain_tool_names_pass_through_and_known_mcp_tools_resolve():
    conn = FakeHydratorConn(mcp_tools=[("fs", "search")])
    closure = _agent_with_tools(["read", "grep", "mcp:fs/search"])

    hydrated = await hydrate_closure_artifacts(conn, "local", closure)

    assert hydrated["nodes"][0]["config"]["skills"]["tools"] == ["read", "grep", "mcp:fs/search"]


@pytest.mark.asyncio
@pytest.mark.parametrize("ref", ["mcp:fs/missing", "mcp:ghost/search", "mcp:no-slash"])
async def test_an_mcp_tool_that_is_not_active_fails_the_cut(ref):
    conn = FakeHydratorConn(mcp_tools=[("fs", "search")])

    with pytest.raises(ArtifactNotResolvable) as caught:
        await hydrate_closure_artifacts(conn, "local", _agent_with_tools(["read", ref]))

    assert caught.value.kind == "tools" and caught.value.missing_names == [ref]
