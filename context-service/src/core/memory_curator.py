import logging
import re
from uuid import uuid4

from ..interfaces import IEmbedder, IMemoryRepository, IVectorStore, VectorResult
from ..models import (
    CreateMemoryRequest,
    Memory,
    MemoryResult,
    MemorySearchRequest,
    UpdateMemoryRequest,
)

logger = logging.getLogger(__name__)
_WORD_RE = re.compile(r"[a-z0-9_]+")


def lexical_overlap_score(query: str, content: str) -> float:
    """Compute token overlap in [0.15, 1.0] when vector embeddings are offline."""
    q_tokens = {tok for tok in _WORD_RE.findall(query.lower()) if len(tok) > 1}
    if not q_tokens:
        return 0.5
    c_tokens = set(_WORD_RE.findall(content.lower()))
    matched = len(q_tokens & c_tokens)
    if matched == 0:
        return 0.15 if query.strip().lower() not in content.lower() else 0.9
    return round(min(1.0, 0.35 + 0.65 * (matched / len(q_tokens))), 4)


def _to_memory_result(memory: Memory, score: float = 1.0) -> MemoryResult:
    return MemoryResult(
        id=memory.id,
        content=memory.content,
        memory_type=memory.memory_type.value,
        scope=memory.scope.value,
        confidence=memory.confidence,
        score=score,
    )


class MemoryCuratorService:
    """Curates durable Postgres memories with best-effort vector indexing when online."""

    def __init__(
        self,
        memory_repo: IMemoryRepository,
        vector_store: IVectorStore,
        embedder: IEmbedder,
    ):
        self._memory_repo = memory_repo
        self._vector_store = vector_store
        self._embedder = embedder

    async def create_memory(self, body: CreateMemoryRequest) -> MemoryResult:
        memory_id = str(uuid4())
        logger.info("create_memory", extra={"memory_id": memory_id, "scope": body.scope.value})
        qdrant_id = await self._try_index_vector(
            memory_id=memory_id,
            content=body.content,
            memory_type=body.memory_type.value,
            scope=body.scope.value,
            scope_id=body.scope_id,
            confidence=body.confidence,
        )
        memory = Memory(
            id=memory_id,
            content=body.content,
            memory_type=body.memory_type,
            scope=body.scope,
            scope_id=body.scope_id,
            confidence=body.confidence,
            provenance=body.provenance,
            qdrant_id=qdrant_id,
        )
        await self._memory_repo.save(memory)
        return _to_memory_result(memory, score=1.0)

    async def get_memory(self, memory_id: str) -> MemoryResult | None:
        memory = await self._memory_repo.get(memory_id)
        if memory is None:
            return None
        await self._memory_repo.increment_access(memory_id)
        return _to_memory_result(memory, score=1.0)

    async def update_memory(self, memory_id: str, body: UpdateMemoryRequest) -> MemoryResult | None:
        memory = await self._memory_repo.get(memory_id)
        if memory is None:
            return None
        updates = self._build_updates(body)
        if body.content is not None:
            next_conf = body.confidence if body.confidence is not None else memory.confidence
            next_type = body.memory_type.value if body.memory_type is not None else memory.memory_type.value
            await self._try_index_vector(
                memory_id=memory_id,
                content=body.content,
                memory_type=next_type,
                scope=memory.scope.value,
                scope_id=memory.scope_id,
                confidence=next_conf,
            )
        await self._memory_repo.update(memory_id, updates)
        updated = await self._memory_repo.get(memory_id)
        return _to_memory_result(updated or memory, score=1.0)

    async def delete_memory(self, memory_id: str) -> bool:
        memory = await self._memory_repo.get(memory_id)
        if memory is None:
            return False
        if memory.qdrant_id:
            await self._try_delete_vector(memory_id)
        await self._memory_repo.delete(memory_id)
        return True

    async def search_memories(self, body: MemorySearchRequest) -> list[MemoryResult]:
        if not body.query.strip():
            return await self._recent_memories(body)
        vector_hits = await self._try_vector_search(body)
        if vector_hits is not None:
            return await self._finalize_vector_hits(vector_hits, body.min_confidence)
        return await self._fallback_postgres_search(body)

    # A blank query means "browse": embedding "" would rank noise, so list newest-first instead.
    async def _recent_memories(self, body: MemorySearchRequest) -> list[MemoryResult]:
        rows = await self._memory_repo.search(body)
        return [_to_memory_result(m, score=m.confidence) for m in rows]

    async def _try_index_vector(
        self, *, memory_id: str, content: str, memory_type: str, scope: str, scope_id: str, confidence: float,
    ) -> str | None:
        try:
            embedding = await self._embedder.embed(content)
            await self._vector_store.upsert(
                id=memory_id,
                embedding=embedding,
                content=content,
                metadata={"memory_type": memory_type, "scope": scope, "scope_id": scope_id, "confidence": confidence},
            )
            return memory_id
        except Exception as exc:
            logger.warning("embedder_unavailable_postgres_only", extra={"memory_id": memory_id, "error": str(exc)})
            return None

    async def _try_delete_vector(self, memory_id: str) -> None:
        try:
            await self._vector_store.delete(memory_id)
        except Exception as exc:
            logger.warning("vector_delete_skipped", extra={"memory_id": memory_id, "error": str(exc)})

    async def _try_vector_search(self, body: MemorySearchRequest) -> list[VectorResult] | None:
        try:
            embedding = await self._embedder.embed(body.query)
            filters = self._build_filters(body)
            return await self._vector_store.search(embedding=embedding, k=body.k, filters=filters)
        except Exception as exc:
            logger.warning("vector_search_unavailable_falling_back_to_postgres", extra={"error": str(exc)})
            return None

    async def _finalize_vector_hits(self, hits: list[VectorResult], min_confidence: float) -> list[MemoryResult]:
        filtered = [r for r in hits if r.metadata.get("confidence", 0) >= min_confidence]
        if filtered:
            await self._memory_repo.increment_access_batch([r.id for r in filtered])
        return [
            MemoryResult(
                id=r.id, content=r.content,
                memory_type=r.metadata.get("memory_type", "fact"),
                scope=r.metadata.get("scope", "project"),
                confidence=r.metadata.get("confidence", 0.8), score=r.score,
            )
            for r in filtered
        ]

    async def _fallback_postgres_search(self, body: MemorySearchRequest) -> list[MemoryResult]:
        wide_req = MemorySearchRequest(
            query=body.query, scope_id=body.scope_id, memory_type=body.memory_type,
            k=max(body.k * 4, 25), min_confidence=body.min_confidence,
        )
        rows = await self._memory_repo.search(wide_req)
        scored = [(_to_memory_result(m, score=round(lexical_overlap_score(body.query, m.content) * m.confidence, 4))) for m in rows]
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[: body.k]

    @staticmethod
    def _build_updates(body: UpdateMemoryRequest) -> dict:
        updates: dict = {}
        if body.content is not None:
            updates["content"] = body.content
        if body.confidence is not None:
            updates["confidence"] = body.confidence
        if body.memory_type is not None:
            updates["memory_type"] = body.memory_type.value
        return updates

    @staticmethod
    def _build_filters(body: MemorySearchRequest) -> dict | None:
        filters: dict = {}
        if body.scope_id:
            filters["scope_id"] = body.scope_id
        if body.memory_type:
            filters["memory_type"] = body.memory_type.value
        return filters or None
