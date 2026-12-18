import pytest

from src.core.compiler import ContextCompiler
from src.core.memory_curator import MemoryCuratorService
from src.interfaces import VectorResult
from src.models import (
    CompileRequest,
    CreateMemoryRequest,
    Memory,
    MemorySearchRequest,
    MemoryType,
    Scope,
    TaskInfo,
    UpdateMemoryRequest,
)


class FakeMemoryRepository:
    def __init__(self) -> None:
        self.rows: dict[str, Memory] = {}

    async def save(self, memory: Memory) -> str:
        self.rows[memory.id] = memory
        return memory.id

    async def get(self, id: str) -> Memory | None:
        return self.rows.get(id)

    async def get_batch(self, ids: list[str]) -> dict[str, Memory]:
        return {mid: self.rows[mid] for mid in ids if mid in self.rows}

    async def search(self, request: MemorySearchRequest) -> list[Memory]:
        items = list(self.rows.values())
        if request.scope_id:
            items = [m for m in items if m.scope_id == request.scope_id]
        if request.memory_type:
            items = [m for m in items if m.memory_type == request.memory_type]
        items = [m for m in items if m.confidence >= request.min_confidence]
        return items[: request.k]

    async def update(self, id: str, updates: dict) -> None:
        cur = self.rows[id]
        data = cur.model_dump()
        if "content" in updates:
            data["content"] = updates["content"]
        if "confidence" in updates:
            data["confidence"] = updates["confidence"]
        if "memory_type" in updates:
            data["memory_type"] = MemoryType(updates["memory_type"])
        self.rows[id] = Memory(**data)

    async def delete(self, id: str) -> None:
        self.rows.pop(id, None)

    async def increment_access(self, id: str) -> None:
        if id in self.rows:
            self.rows[id].access_count += 1

    async def increment_access_batch(self, ids: list[str]) -> None:
        for mid in ids:
            await self.increment_access(mid)

    async def get_graph_fact_access_batch(self, uuids: list[str]) -> dict[str, int]:
        return {}

    async def increment_graph_fact_access_batch(self, uuids: list[str]) -> None:
        return None


class FakeVectorStore:
    def __init__(self) -> None:
        self.points: dict[str, VectorResult] = {}

    async def upsert(self, id: str, embedding: list[float], content: str, metadata: dict) -> None:
        self.points[id] = VectorResult(id=id, content=content, metadata=metadata, score=0.92)

    async def search(self, embedding: list[float], k: int, filters: dict | None = None) -> list[VectorResult]:
        return list(self.points.values())[:k]

    async def delete(self, id: str) -> None:
        self.points.pop(id, None)


class FakeOnlineEmbedder:
    async def embed(self, text: str) -> list[float]:
        return [0.25, 0.75]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [[0.25, 0.75] for _ in texts]


class FakeOfflineEmbedder:
    async def embed(self, text: str) -> list[float]:
        raise ConnectionError("embedding host unreachable")

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        raise ConnectionError("embedding host unreachable")


@pytest.mark.asyncio
async def test_memory_curator_happy_path_indexes_and_searches_vectors() -> None:
    repo = FakeMemoryRepository()
    vectors = FakeVectorStore()
    curator = MemoryCuratorService(repo, vectors, FakeOnlineEmbedder())

    created = await curator.create_memory(
        CreateMemoryRequest(
            content="Always run Semgrep before opening a PR.",
            memory_type=MemoryType.LESSON,
            scope=Scope.ORG,
            scope_id="global",
            confidence=0.9,
        )
    )
    assert created.id in vectors.points

    found = await curator.search_memories(MemorySearchRequest(query="Semgrep PR", k=5))
    assert len(found) == 1
    assert found[0].id == created.id


@pytest.mark.asyncio
async def test_memory_curator_and_compiler_degrade_to_postgres_when_embedder_offline() -> None:
    repo = FakeMemoryRepository()
    vectors = FakeVectorStore()
    offline = FakeOfflineEmbedder()
    curator = MemoryCuratorService(repo, vectors, offline)

    created = await curator.create_memory(
        CreateMemoryRequest(
            content="Pin pure core domain boundaries behind ports for Airplane Test.",
            memory_type=MemoryType.PATTERN,
            scope=Scope.ORG,
            scope_id="global",
            confidence=0.85,
        )
    )
    assert repo.rows[created.id].qdrant_id is None

    hits = await curator.search_memories(MemorySearchRequest(query="Airplane Test ports", k=5))
    assert len(hits) == 1
    assert hits[0].id == created.id

    updated = await curator.update_memory(created.id, UpdateMemoryRequest(confidence=0.95))
    assert updated is not None
    assert updated.confidence == 0.95

    compiler = ContextCompiler(vector_store=vectors, embedder=offline, memory_repo=repo)
    compiled = await compiler.compile(
        CompileRequest(
            agent_role="coder",
            task=TaskInfo(id="t-1", title="Enforce Airplane Test ports"),
            token_budget=4000,
            include_graph=True,
        )
    )
    assert compiled.metadata.tokens_budget == 4000
    assert compiled.metadata.memories_included == 1
    assert compiled.metadata.tokens_used > 0

    assert await curator.delete_memory(created.id) is True
    assert await curator.get_memory(created.id) is None


@pytest.mark.asyncio
async def test_blank_query_lists_recent_memories_without_embedding() -> None:
    repo = FakeMemoryRepository()
    curator = MemoryCuratorService(repo, FakeVectorStore(), FakeOfflineEmbedder())
    created = await curator.create_memory(
        CreateMemoryRequest(
            content="Browse me without a query.", memory_type=MemoryType.LESSON,
            scope=Scope.ORG, scope_id="global", confidence=0.7,
        )
    )
    hits = await curator.search_memories(MemorySearchRequest(query="   ", k=20))
    assert [h.id for h in hits] == [created.id]
