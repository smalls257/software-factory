import logging
import time
from uuid import uuid4

from ..interfaces import IEmbedder, IExtractor, IGraphStore, IMemoryRepository, IVectorStore
from ..models import (
    ExtractRequest,
    ExtractionResult,
    Memory,
    MemoryResult,
    MemoryType,
    Scope,
)

logger = logging.getLogger(__name__)


class ExtractionOrchestrator:
    """
    Runs after each agent completion.

    Phase 1: Extracts structured memories → Qdrant + Postgres.
    Phase 2: Also ingests conversation as a Graphiti episode → FalkorDB entity/relationship graph.
    """

    def __init__(
        self,
        extractor: IExtractor,
        vector_store: IVectorStore,
        embedder: IEmbedder,
        memory_repo: IMemoryRepository,
        graphiti_store: IGraphStore | None = None,
    ):
        self._extractor = extractor
        self._vector_store = vector_store
        self._embedder = embedder
        self._memory_repo = memory_repo
        self._graphiti = graphiti_store

    async def extract(self, request: ExtractRequest) -> ExtractionResult:
        start = time.monotonic()

        metadata = {
            "run_id": request.run_id,
            "task_id": request.task_id,
            "agent_role": request.agent_role,
            "project_id": request.project_id,
        }

        extracted = await self._extractor.extract_memories(
            conversation=request.conversation,
            result=request.result,
            metadata=metadata,
        )

        if not extracted:
            return ExtractionResult(
                memories_created=[],
                processing_time_ms=int((time.monotonic() - start) * 1000),
            )

        # Embed all memories in one batch
        embeddings = await self._embedder.embed_batch([m.content for m in extracted])

        created: list[MemoryResult] = []
        scope, scope_id = _determine_scope(request)

        for item, embedding in zip(extracted, embeddings):
            memory_id = str(uuid4())
            memory = Memory(
                id=memory_id,
                content=item.content,
                memory_type=MemoryType(item.type),
                scope=scope,
                scope_id=scope_id,
                confidence=item.confidence,
                provenance={
                    "source": "agent_run",
                    "run_id": request.run_id,
                    "task_id": request.task_id,
                    "agent_role": request.agent_role,
                },
                qdrant_id=memory_id,
            )

            qdrant_metadata = {
                "memory_type": memory.memory_type.value,
                "scope": memory.scope.value,
                "scope_id": memory.scope_id,
                "confidence": memory.confidence,
            }

            await self._vector_store.upsert(
                id=memory_id,
                embedding=embedding,
                content=memory.content,
                metadata=qdrant_metadata,
            )
            await self._memory_repo.save(memory)

            created.append(MemoryResult(
                id=memory_id,
                content=memory.content,
                memory_type=memory.memory_type.value,
                scope=memory.scope.value,
                confidence=memory.confidence,
                score=1.0,
            ))

        # Phase 2: ingest conversation as a Graphiti episode
        # Graphiti automatically extracts entities + relationships into FalkorDB
        if self._graphiti and request.conversation:
            try:
                episode_name = f"run:{request.run_id}:{request.agent_role}"
                source_desc = (
                    f"Agent run — role: {request.agent_role}, "
                    f"task: {request.task_id}, "
                    f"status: {request.result.get('status', 'unknown')}"
                )
                await self._graphiti.add_episode(
                    name=episode_name,
                    body=request.conversation[:8000],  # guard long conversations
                    source_description=source_desc,
                )
                logger.info("Graph episode ingested for run %s", request.run_id)
            except Exception as e:
                logger.warning("Graph episode ingestion failed: %s", e)

        return ExtractionResult(
            memories_created=created,
            processing_time_ms=int((time.monotonic() - start) * 1000),
        )


def _determine_scope(request: ExtractRequest) -> tuple[Scope, str]:
    if request.project_id:
        return Scope.PROJECT, request.project_id
    # Fall back to repo scope using task_id prefix, or org-level default
    return Scope.ORG, "default"
