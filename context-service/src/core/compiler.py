import asyncio
import logging
import time
from uuid import uuid4

from ..interfaces import IEmbedder, IGraphStore, IMemoryRepository, IVectorStore, VectorResult
from ..models import (
    CompilationMetadata,
    CompiledContext,
    CompiledPayload,
    CompileRequest,
    MemoryResult,
    MemorySearchRequest,
)
from .budget import BudgetResult, TokenBudgetAllocator
from .memory_curator import lexical_overlap_score
from .scoring import ScoringEngine, ScoringWeights

logger = logging.getLogger(__name__)


class ContextCompiler:
    """
    Compiles supplemental context for agent invocations.

    Multi-signal pipeline:
      1. Vector search (Qdrant)
      2. Batch-fetch memory metadata for scoring signals (Postgres)
      3. Score memories using per-role ScoringWeights
      4. Graph facts (Graphiti) + access count scoring
      5. Token budget allocation across sections
      6. Fire-and-forget access count increments
    """

    def __init__(
        self,
        vector_store: IVectorStore,
        embedder: IEmbedder,
        memory_repo: IMemoryRepository,
        *,
        default_search_k: int = 20,
        graphiti_store: IGraphStore | None = None,
        scoring_engine: ScoringEngine | None = None,
        budget_allocator: TokenBudgetAllocator | None = None,
    ):
        self._vector_store = vector_store
        self._embedder = embedder
        self._memory_repo = memory_repo
        self._default_search_k = default_search_k
        self._graphiti = graphiti_store
        self._scoring = scoring_engine or ScoringEngine()
        self._budget = budget_allocator or TokenBudgetAllocator()

    async def compile(self, request: CompileRequest) -> CompiledContext:
        start = time.monotonic()

        embedding = await self._embed_query(request, start)
        if embedding is None:
            scored_memories = await self._fallback_postgres_memories(request)
            result = self._allocate_budget(scored_memories, [], request)
            self._increment_access_counts(result)
            return _build_compiled_context(result, self._scoring.weights, start, request.token_budget)

        scored_memories = await self._search_and_score(embedding, request)
        scored_graph = await self._score_graph(request)
        result = self._allocate_budget(scored_memories, scored_graph, request)
        self._increment_access_counts(result)

        return _build_compiled_context(result, self._scoring.weights, start, request.token_budget)

    async def _fallback_postgres_memories(self, request: CompileRequest) -> list:
        query = _build_query(request)
        rows = await self._memory_repo.search(
            MemorySearchRequest(query=query, scope_id=request.project_id, k=self._default_search_k)
        )
        if not rows:
            return []
        candidates = [
            VectorResult(
                id=m.id,
                content=m.content,
                metadata={"scope": m.scope.value, "scope_id": m.scope_id, "memory_type": m.memory_type.value},
                score=lexical_overlap_score(query, m.content),
            )
            for m in rows
        ]
        return self._scoring.score_memories(
            candidates=candidates,
            memory_metadata={m.id: m for m in rows},
            request_project_id=request.project_id,
        )

    async def _embed_query(self, request: CompileRequest, start: float) -> list[float] | None:
        query = _build_query(request)
        try:
            return await self._embedder.embed(query)
        except Exception as exc:
            logger.warning("Embedder unavailable, returning empty context: %s", exc)
            return None

    async def _search_and_score(self, embedding: list[float], request: CompileRequest) -> list:
        filters: dict = {}
        if request.project_id:
            filters["scope_id"] = request.project_id

        candidates = await self._vector_store.search(
            embedding=embedding,
            k=self._default_search_k,
            filters=filters if filters else None,
        )

        candidate_ids = [c.id for c in candidates]
        memory_metadata = await self._memory_repo.get_batch(candidate_ids)

        return self._scoring.score_memories(
            candidates=candidates,
            memory_metadata=memory_metadata,
            request_project_id=request.project_id,
        )

    async def _score_graph(self, request: CompileRequest) -> list:
        if not self._graphiti or not request.include_graph:
            return []
        try:
            query = _build_query(request)
            raw_facts = await self._graphiti.search(query, k=10)
            fact_uuids = [f["uuid"] for f in raw_facts if f.get("uuid")]
            access_counts = await self._memory_repo.get_graph_fact_access_batch(fact_uuids)
            return self._scoring.score_graph_facts(
                facts=raw_facts,
                access_counts=access_counts,
                request_project_id=request.project_id,
            )
        except Exception as e:
            logger.warning("Graph search skipped: %s", e)
            return []

    def _allocate_budget(self, scored_memories: list, scored_graph: list, request: CompileRequest) -> BudgetResult:
        return self._budget.allocate(
            memories=scored_memories,
            graph_facts=scored_graph,
            total_budget=request.token_budget,
            include_graph=request.include_graph,
        )

    def _increment_access_counts(self, result: BudgetResult) -> None:
        included_memory_ids = [i.id for i in result.included if i.source == "memory"]
        included_graph_ids = [i.id for i in result.included if i.source == "graph_fact"]
        if included_memory_ids:
            asyncio.create_task(
                self._memory_repo.increment_access_batch(included_memory_ids)
            )
        if included_graph_ids:
            asyncio.create_task(
                self._memory_repo.increment_graph_fact_access_batch(included_graph_ids)
            )


def _build_query(request: CompileRequest) -> str:
    parts = [request.task.title]
    if request.task.description:
        parts.append(request.task.description)
    if request.task.directory_scope:
        parts.append(f"directory: {request.task.directory_scope}")
    parts.append(f"agent role: {request.agent_role}")
    return " ".join(parts)


def _build_compiled_context(result: BudgetResult, weights: ScoringWeights, start: float, token_budget: int) -> CompiledContext:
    memories_out = [_scored_to_memory_result(i) for i in result.included]
    elapsed_ms = int((time.monotonic() - start) * 1000)
    return CompiledContext(
        context_id=str(uuid4()),
        compiled_payload=CompiledPayload(memories=memories_out, entities=[]),
        metadata=CompilationMetadata(
            tokens_used=result.total_tokens_used,
            tokens_budget=token_budget,
            memories_included=len([i for i in result.included if i.source == "memory"]),
            memories_excluded=len([i for i in result.excluded if i.source == "memory"]),
            compilation_time_ms=elapsed_ms,
            tokens_by_section=result.tokens_by_section,
            scoring_weights_used=weights.__dict__,
        ),
    )


def _scored_to_memory_result(item) -> MemoryResult:
    return MemoryResult(
        id=item.id,
        content=item.content,
        memory_type=item.memory_type,
        scope=item.scope,
        confidence=item.confidence,
        score=item.composite_score,
        source=item.source,
        signals=item.signals,
    )
