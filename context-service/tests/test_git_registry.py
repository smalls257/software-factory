from __future__ import annotations

import asyncio
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

import asyncpg
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.git_sync import _git_auth_env, sync_artifact_source
from src.git_sync_parsers import parse_repository
from src.implementations.artifact_source_repository import ArtifactSourceRepository
from src.implementations.plugin_repository import PluginRepository
from src.implementations.prompt_repository import PromptRepository
from src.implementations.skill_repository import SkillRepository
from src.models.artifact_models import ArtifactSource, Plugin, Prompt, Skill
from src.routers import artifact_sources, plugins, prompts, skills
from tests.test_mcp_server_repository import FakeMcpServerRepository


class FakeArtifactSourceRepository:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], ArtifactSource] = {}

    async def create(self, source: ArtifactSource) -> ArtifactSource:
        self._items[(source.namespace, source.name)] = source
        return source

    async def get_by_name(self, name: str, namespace: str = "local") -> ArtifactSource | None:
        return self._items.get((namespace, name))

    async def list_all(self, *, namespace: str = "local", enabled: bool | None = None) -> list[ArtifactSource]:
        rows = [s for (ns, _), s in self._items.items() if ns == namespace]
        if enabled is not None:
            rows = [s for s in rows if s.enabled == enabled]
        return sorted(rows, key=lambda s: s.name)

    async def update(self, name: str, updates: dict, namespace: str = "local") -> ArtifactSource | None:
        existing = self._items.get((namespace, name))
        if not existing:
            return None
        updated = existing.model_copy(update=updates)
        self._items[(namespace, name)] = updated
        return updated

    async def record_sync_result(
        self, name: str, *, status: str, commit_sha: str | None = None, error: str | None = None, namespace: str = "local"
    ) -> ArtifactSource | None:
        existing = self._items.get((namespace, name))
        if not existing:
            return None
        updated = existing.model_copy(update={
            "last_synced_at": datetime.utcnow(),
            "last_commit_sha": commit_sha if commit_sha is not None else existing.last_commit_sha,
            "last_sync_status": status,
            "last_sync_error": error,
        })
        self._items[(namespace, name)] = updated
        return updated

    async def delete(self, name: str, namespace: str = "local") -> bool:
        return self._items.pop((namespace, name), None) is not None


class FakeSkillRepository:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Skill] = {}

    async def create(self, skill: Skill) -> Skill:
        self._items[(skill.namespace, skill.name)] = skill
        return skill

    async def upsert_from_source(self, skill: Skill) -> Skill:
        self._items[(skill.namespace, skill.name)] = skill
        return skill

    async def get_by_name(self, name: str, namespace: str = "local") -> Skill | None:
        return self._items.get((namespace, name))

    async def list_all(
        self, *, namespace: str = "local", is_active: bool | None = None, source_id: str | None = None
    ) -> list[Skill]:
        rows = [s for (ns, _), s in self._items.items() if ns == namespace]
        if is_active is not None:
            rows = [s for s in rows if s.is_active == is_active]
        if source_id is not None:
            rows = [s for s in rows if s.source_id == source_id]
        return sorted(rows, key=lambda s: s.name)

    async def update(self, name: str, updates: dict, namespace: str = "local") -> Skill | None:
        existing = self._items.get((namespace, name))
        if not existing:
            return None
        updated = existing.model_copy(update={**updates, "version": existing.version + 1})
        self._items[(namespace, name)] = updated
        return updated

    async def delete(self, name: str, namespace: str = "local") -> bool:
        return self._items.pop((namespace, name), None) is not None


class FakePromptRepository:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Prompt] = {}

    async def create(self, prompt: Prompt) -> Prompt:
        self._items[(prompt.namespace, prompt.name)] = prompt
        return prompt

    async def upsert_from_source(self, prompt: Prompt) -> Prompt:
        self._items[(prompt.namespace, prompt.name)] = prompt
        return prompt

    async def get_by_name(self, name: str, namespace: str = "local") -> Prompt | None:
        return self._items.get((namespace, name))

    async def list_all(
        self, *, namespace: str = "local", is_active: bool | None = None, source_id: str | None = None
    ) -> list[Prompt]:
        rows = [p for (ns, _), p in self._items.items() if ns == namespace]
        if is_active is not None:
            rows = [p for p in rows if p.is_active == is_active]
        if source_id is not None:
            rows = [p for p in rows if p.source_id == source_id]
        return sorted(rows, key=lambda p: p.name)

    async def update(self, name: str, updates: dict, namespace: str = "local") -> Prompt | None:
        existing = self._items.get((namespace, name))
        if not existing:
            return None
        updated = existing.model_copy(update={**updates, "version": existing.version + 1})
        self._items[(namespace, name)] = updated
        return updated

    async def delete(self, name: str, namespace: str = "local") -> bool:
        return self._items.pop((namespace, name), None) is not None


class FakePluginRepository:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Plugin] = {}

    async def create(self, plugin: Plugin) -> Plugin:
        self._items[(plugin.namespace, plugin.name)] = plugin
        return plugin

    async def upsert_from_source(self, plugin: Plugin) -> Plugin:
        self._items[(plugin.namespace, plugin.name)] = plugin
        return plugin

    async def get_by_name(self, name: str, namespace: str = "local") -> Plugin | None:
        return self._items.get((namespace, name))

    async def list_all(
        self, *, namespace: str = "local", enabled: bool | None = None, kind: str | None = None, source_id: str | None = None
    ) -> list[Plugin]:
        rows = [p for (ns, _), p in self._items.items() if ns == namespace]
        if enabled is not None:
            rows = [p for p in rows if p.enabled == enabled]
        if kind is not None:
            rows = [p for p in rows if p.kind == kind]
        if source_id is not None:
            rows = [p for p in rows if p.source_id == source_id]
        return sorted(rows, key=lambda p: p.name)

    async def update(self, name: str, updates: dict, namespace: str = "local") -> Plugin | None:
        existing = self._items.get((namespace, name))
        if not existing:
            return None
        updated = existing.model_copy(update=updates)
        self._items[(namespace, name)] = updated
        return updated

    async def toggle(self, name: str, namespace: str = "local") -> Plugin | None:
        existing = self._items.get((namespace, name))
        if not existing:
            return None
        updated = existing.model_copy(update={"enabled": not existing.enabled})
        self._items[(namespace, name)] = updated
        return updated

    async def delete(self, name: str, namespace: str = "local") -> bool:
        return self._items.pop((namespace, name), None) is not None


class FakeLoopRepository:
    def __init__(self) -> None:
        self.published: list[dict] = []

    async def publish_loop_version(self, definition: dict) -> dict:
        self.published.append(definition)
        return definition


def _make_app():
    app = FastAPI()
    app.include_router(artifact_sources.router)
    app.include_router(skills.router)
    app.include_router(prompts.router)
    app.include_router(plugins.router)
    app.state.artifact_source_repo = FakeArtifactSourceRepository()
    app.state.skill_repo = FakeSkillRepository()
    app.state.prompt_repo = FakePromptRepository()
    app.state.plugin_repo = FakePluginRepository()
    app.state.mcp_server_repo = FakeMcpServerRepository()
    app.state.loop_repo = FakeLoopRepository()
    return app


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True,
        env={**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
             "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"},
    )
    return res.stdout.strip()


def _write_sample_repo(root: Path) -> None:
    (root / "skills" / "triage").mkdir(parents=True)
    (root / "skills" / "triage" / "SKILL.md").write_text(
        "---\nname: triage\nversion: 2\ndescription: Triage bugs\ntools: [read_file, grep]\ntags: [ops]\n---\nInspect failing logs.\n",
        encoding="utf-8",
    )
    (root / ".agents" / "skills" / "audit").mkdir(parents=True)
    (root / ".agents" / "skills" / "audit" / "SKILL.md").write_text(
        "---\ndescription: Security audit\n---\nCheck secrets.\n", encoding="utf-8"
    )
    (root / "prompts" / "security").mkdir(parents=True)
    (root / "prompts" / "security" / "review.md").write_text(
        "---\ndescription: Review PR\nparameters: [{name: diff, type: string}]\ntags: [review]\n---\nReview {{diff}}.\n",
        encoding="utf-8",
    )
    (root / "mcps").mkdir(parents=True)
    (root / ".mcp.json").write_text(json.dumps({
        "mcpServers": {"fs": {"command": "npx", "args": ["-y", "fs-mcp"], "env": {"LOG_LEVEL": "debug"}}}
    }), encoding="utf-8")
    (root / "mcps" / "remote.json").write_text(json.dumps({
        "name": "remote_docs", "transport": "http", "url": "https://docs.example.com/mcp", "headers": {"Accept": "application/json"}
    }), encoding="utf-8")
    (root / "plugins" / "bundle-one").mkdir(parents=True)
    (root / "plugins" / "bundle-one" / "plugin.json").write_text(
        json.dumps({"name": "bundle-one", "version": "1.2.0", "description": "Bundle"}), encoding="utf-8"
    )
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "claude-root-plugin", "version": "0.1.0"}), encoding="utf-8"
    )
    (root / "factory-plugin.json").write_text(
        json.dumps({"name": "factory-root-plugin", "version": "2.0.0"}), encoding="utf-8"
    )
    (root / "loops").mkdir(parents=True)
    (root / "loops" / "smoke.json").write_text(
        json.dumps({"name": "smoke_loop", "description": "Smoke", "graph": {"nodes": [], "edges": []}}),
        encoding="utf-8",
    )


def test_parse_repository_extracts_all_artifact_types(tmp_path: Path):
    _write_sample_repo(tmp_path)
    parsed = parse_repository(tmp_path)
    assert {s.name for s in parsed.skills} == {"triage", "audit"}
    triage = next(s for s in parsed.skills if s.name == "triage")
    assert triage.version == 2
    assert triage.tools == ["read_file", "grep"]
    assert triage.source_path == "skills/triage/SKILL.md"
    assert parsed.prompts[0].name == "security/review"
    assert parsed.prompts[0].source_path == "prompts/security/review.md"
    assert {m.name: m.transport for m in parsed.mcp_servers} == {"fs": "stdio", "remote_docs": "streamable_http"}
    assert {p.name for p in parsed.plugins} == {"bundle-one", "claude-root-plugin", "factory-root-plugin"}
    assert [l.name for l in parsed.loops] == ["smoke_loop"]


def test_parse_repository_fails_loudly_on_bad_yaml_and_path_escape(tmp_path: Path):
    (tmp_path / "skills" / "broken").mkdir(parents=True)
    (tmp_path / "skills" / "broken" / "SKILL.md").write_text("---\nname: [unterminated\n---\nbody", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid YAML frontmatter"):
        parse_repository(tmp_path)
    with pytest.raises(ValueError, match="escapes repository root"):
        parse_repository(tmp_path, path_prefix="../../etc")


def test_sync_from_bare_git_repo_and_resync_on_new_commit(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FACTORY_REGISTRY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "npx -y fs-mcp")
    bare = tmp_path / "bare.git"
    bare.mkdir()
    _git(bare, "init", "--bare", "--initial-branch=main")
    work = tmp_path / "work"
    _git(tmp_path, "clone", bare.as_uri(), str(work))
    _write_sample_repo(work)
    _git(work, "add", ".")
    _git(work, "commit", "-m", "initial")
    _git(work, "push", "origin", "main")
    sha1 = _git(work, "rev-parse", "HEAD")

    app = _make_app()
    client = TestClient(app)
    res = client.post("/api/sources", json={"name": "team-repo", "kind": "git_repo", "repo_url": bare.as_uri(), "branch": "main"})
    assert res.status_code == 201
    source_id = res.json()["id"]

    sync_res = client.post("/api/sources/team-repo/sync")
    assert sync_res.status_code == 200
    body = sync_res.json()
    assert body["status"] == "ok"
    assert body["commit_sha"] == sha1
    assert body["skills_synced"] == 2
    assert body["prompts_synced"] == 1
    assert (body["plugins_synced"], body["mcp_servers_synced"]) == (3, 2)
    assert body["loops_synced"] == 1

    skill = client.get("/api/skills/triage").json()
    assert skill["source_id"] == source_id
    assert skill["source_path"] == "skills/triage/SKILL.md"
    assert skill["source_commit_sha"] == sha1

    # Push a new commit and re-sync
    (work / "skills" / "triage" / "SKILL.md").write_text("---\nname: triage\ndescription: Updated triage\n---\nNew body\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "update triage")
    _git(work, "push", "origin", "main")
    sha2 = _git(work, "rev-parse", "HEAD")

    sync2 = client.post("/api/sources/team-repo/sync")
    assert sync2.status_code == 200
    assert sync2.json()["commit_sha"] == sha2
    assert client.get("/api/skills/triage").json()["description"] == "Updated triage"
    assert client.get("/api/sources/team-repo").json()["last_sync_status"] == "ok"


@pytest.mark.asyncio
async def test_git_auth_env_uses_ephemeral_askpass_without_secret_on_disk():
    askpass_path = None
    with _git_auth_env("super-secret-pat-value") as env:
        askpass_path = Path(env["GIT_ASKPASS"])
        assert askpass_path.is_file()
        assert env["FACTORY_GIT_TOKEN"] == "super-secret-pat-value"
        assert "super-secret-pat-value" not in askpass_path.read_text(encoding="utf-8")
    assert askpass_path is not None and not askpass_path.exists()


@pytest.mark.asyncio
async def test_external_plugin_http_sync_and_failure():
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        req = (await reader.read(4096)).decode("utf-8", errors="replace")
        path = req.split(" ")[1] if " " in req else "/"
        if path == "/good.json":
            body = json.dumps({"name": "ext-plugin", "version": "3.1.0", "description": "External"}).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        else:
            writer.write(b"HTTP/1.1 500 Internal Server Error\r\nContent-Length: 4\r\n\r\nfail")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        app = _make_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/sources", json={"name": "ext-good", "kind": "external_plugin", "repo_url": f"http://127.0.0.1:{port}/good.json"})
            sync_ok = await client.post("/api/sources/ext-good/sync")
            assert sync_ok.status_code == 200
            plugin = (await client.get("/api/plugins/ext-plugin")).json()
            assert plugin["kind"] == "external"
            assert plugin["version"] == "3.1.0"

            await client.post("/api/sources", json={"name": "ext-bad", "kind": "external_plugin", "repo_url": f"http://127.0.0.1:{port}/bad.json"})
            sync_bad = await client.post("/api/sources/ext-bad/sync")
            assert sync_bad.status_code == 502
            assert (await client.get("/api/sources/ext-bad")).json()["last_sync_status"] == "error"
    finally:
        server.close()
        await server.wait_closed()


def test_crud_routers_for_sources_skills_prompts_and_plugins():
    client = TestClient(_make_app())

    # Sources CRUD + nullable clear
    assert client.post("/api/sources", json={
        "name": "s1", "kind": "git_repo", "repo_url": "https://example.com/a.git",
        "auth_mode": "github_read",
    }).status_code == 201
    assert client.post("/api/sources", json={"name": "s1", "kind": "git_repo", "repo_url": "x"}).status_code == 409
    assert client.put("/api/sources/s1", json={"auth_mode": "none"}).json()["auth_mode"] == "none"
    assert client.delete("/api/sources/s1").status_code == 204
    assert client.get("/api/sources/s1").status_code == 404

    # Skills CRUD
    assert client.post("/api/skills", json={"name": "sk1", "description": "d1", "instructions": "i1"}).status_code == 201
    assert client.put("/api/skills/sk1", json={"description": "d2"}).json()["version"] == 2
    assert client.delete("/api/skills/sk1").status_code == 204
    assert client.get("/api/skills/sk1").status_code == 404

    # Prompts CRUD (including nested name)
    assert client.post("/api/prompts", json={"name": "code/review", "template": "Check {{x}}"}).status_code == 201
    assert client.get("/api/prompts/code/review").status_code == 200
    assert client.put("/api/prompts/code/review", json={"template": "New"}).json()["version"] == 2
    assert client.delete("/api/prompts/code/review").status_code == 204

    # Plugins CRUD + toggle
    assert client.post("/api/plugins", json={"name": "pl1", "kind": "git_bundle", "enabled": True}).status_code == 201
    assert client.post("/api/plugins/pl1/toggle").json()["enabled"] is False
    assert client.post("/api/plugins/pl1/toggle").json()["enabled"] is True
    assert client.post("/api/plugins/missing/toggle").status_code == 404
    assert client.delete("/api/plugins/pl1").status_code == 204


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_migration_049_and_repositories_roundtrip(tmp_path: Path, monkeypatch):
    db_url = os.getenv("TEST_POSTGRES_URL", "postgresql://postgres:postgres@localhost:5432/factory_orchestrator")
    pool = await asyncpg.create_pool(db_url)
    sql = (Path(__file__).resolve().parents[1] / "migrations" / "049_artifact_registry.sql").read_text(encoding="utf-8")
    try:
        async with pool.acquire() as conn:
            await conn.execute(sql)
            await conn.execute(sql)  # idempotent re-run

        src_repo = ArtifactSourceRepository(pool)
        sk_repo = SkillRepository(pool)
        pr_repo = PromptRepository(pool)
        pl_repo = PluginRepository(pool)

        bare = tmp_path / "pg-bare.git"
        bare.mkdir()
        _git(bare, "init", "--bare", "--initial-branch=main")
        work = tmp_path / "pg-work"
        _git(tmp_path, "clone", bare.as_uri(), str(work))
        (work / "skills" / "test-pg-skill").mkdir(parents=True)
        (work / "skills" / "test-pg-skill" / "SKILL.md").write_text("---\ndescription: PG skill\n---\nRun\n", encoding="utf-8")
        (work / "prompts").mkdir(parents=True)
        (work / "prompts" / "test-pg-prompt.md").write_text("---\ndescription: PG prompt\n---\nHi\n", encoding="utf-8")
        (work / "plugins" / "test-pg-plugin").mkdir(parents=True)
        (work / "plugins" / "test-pg-plugin" / "plugin.json").write_text(json.dumps({"name": "test-pg-plugin"}), encoding="utf-8")
        _git(work, "add", ".")
        _git(work, "commit", "-m", "pg")
        _git(work, "push", "origin", "main")

        monkeypatch.setenv("FACTORY_REGISTRY_CACHE_DIR", str(tmp_path / "pg-cache"))
        src = await src_repo.create(ArtifactSource(name="test-pg-src", kind="git_repo", repo_url=bare.as_uri(), branch="main"))
        outcome = await sync_artifact_source(src, source_repo=src_repo, skill_repo=sk_repo, prompt_repo=pr_repo, plugin_repo=pl_repo)
        assert outcome.status == "ok"
        assert (await sk_repo.get_by_name("test-pg-skill")).source_id == src.id
        assert (await pr_repo.get_by_name("test-pg-prompt")).source_id == src.id
        toggled = await pl_repo.toggle("test-pg-plugin")
        assert toggled is not None and toggled.enabled is False

        assert await src_repo.delete("test-pg-src") is True
        # ON DELETE SET NULL preserves artifact with source_id=None
        assert (await sk_repo.get_by_name("test-pg-skill")).source_id is None
    finally:
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM skills WHERE name LIKE 'test-%'")
            await conn.execute("DELETE FROM prompts WHERE name LIKE 'test-%'")
            await conn.execute("DELETE FROM plugins WHERE name LIKE 'test-%'")
            await conn.execute("DELETE FROM artifact_sources WHERE name LIKE 'test-%'")
        await pool.close()
