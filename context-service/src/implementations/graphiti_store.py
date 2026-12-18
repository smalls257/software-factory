"""
Graphiti + FalkorDB implementation of graph store and temporal memory.

Graphiti handles:
- Entity and relationship extraction from episode text (via LLM)
- Temporal validity tracking
- Hybrid search (semantic + BM25)

We configure it to use:
- LLM: Qwen3-Coder-Next-UD-Q4_K_XL via llama.cpp OpenAI-compatible API
- Embedder: Qwen3-Embedding-8B-Q8_0 via llama.cpp OpenAI-compatible API
- Graph: FalkorDB
"""

import asyncio
import logging
from datetime import datetime

from graphiti_core import Graphiti
from graphiti_core.driver.falkordb_driver import FalkorDriver
from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
from graphiti_core.llm_client.openai_client import LLMConfig
from graphiti_core.nodes import EpisodeType

from ..config import settings
from .llm_client import LlamaCppLLMClient

logger = logging.getLogger(__name__)


def build_graphiti() -> Graphiti:
    """Construct a Graphiti instance backed by FalkorDB and local llama.cpp."""
    llm_client = LlamaCppLLMClient(
        config=LLMConfig(
            api_key="local",
            model=settings.llama_cpp_chat_model,
            small_model=settings.llama_cpp_chat_model,  # Graphiti uses small_model for lightweight ops
            base_url=f"{settings.llama_cpp_url}/v1",
        )
    )

    embedder = OpenAIEmbedder(
        config=OpenAIEmbedderConfig(
            api_key="local",
            embedding_model=settings.llama_cpp_embed_model,
            base_url=f"{settings.llama_cpp_url}/v1",
            embedding_dim=settings.embedding_dim,
        )
    )

    host, port = _parse_falkordb_url(settings.falkordb_url)
    driver = FalkorDriver(host=host, port=port)

    return Graphiti(
        graph_driver=driver,
        llm_client=llm_client,
        embedder=embedder,
    )


class GraphitiStore:
    """Thin wrapper around Graphiti for episode ingestion and graph search."""

    def __init__(self, graphiti: Graphiti):
        self._g = graphiti

    async def initialize(self) -> None:
        """Create indices and constraints. Safe to call on every startup."""
        await self._g.build_indices_and_constraints()
        logger.info("Graphiti indices ready")

    async def add_episode(
        self,
        name: str,
        body: str,
        source_description: str,
        reference_time: datetime | None = None,
    ) -> None:
        """
        Ingest a text episode. Graphiti extracts entities and relationships
        automatically using the configured LLM.
        """
        await self._g.add_episode(
            name=name,
            episode_body=body,
            source=EpisodeType.text,
            source_description=source_description,
            reference_time=reference_time or datetime.utcnow(),
            group_id="factory",  # FalkorDB default "\\_" fails its own validator
        )

    async def search(self, query: str, k: int = 5) -> list[dict]:
        """
        Hybrid search over the knowledge graph.
        Returns a list of fact dicts with keys: fact, uuid, valid_at, invalid_at.
        """
        try:
            results = await asyncio.wait_for(
                self._g.search(query, num_results=k, group_ids=["factory"]),
                timeout=5.0,
            )
            return [
                {
                    "fact": r.fact,
                    "uuid": str(r.uuid),
                    "valid_at": r.valid_at.isoformat() if r.valid_at else None,
                    "invalid_at": r.invalid_at.isoformat() if r.invalid_at else None,
                }
                for r in results
            ]
        except Exception as e:
            logger.warning("Graph search failed: %s", e)
            return []

    async def close(self) -> None:
        await self._g.close()


def _parse_falkordb_url(url: str) -> tuple[str, int]:
    """Parse redis://host:port into (host, port)."""
    url = url.replace("redis://", "").replace("falkordb://", "")
    if ":" in url:
        host, port_str = url.rsplit(":", 1)
        return host, int(port_str)
    return url, 6379
