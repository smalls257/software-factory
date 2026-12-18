from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointIdsList,
    PointStruct,
    VectorParams,
)

from ..config import settings
from ..interfaces import VectorResult


class QdrantVectorStore:
    """Stores and searches memory embeddings via Qdrant."""

    def __init__(self, client: AsyncQdrantClient):
        self._client = client
        self._collection = settings.qdrant_collection

    async def ensure_collection(self) -> None:
        """Create the collection if it doesn't exist."""
        collections = await self._client.get_collections()
        names = [c.name for c in collections.collections]
        if self._collection not in names:
            await self._client.create_collection(
                collection_name=self._collection,
                vectors_config=VectorParams(
                    size=settings.embedding_dim,
                    distance=Distance.COSINE,
                ),
            )

    async def search(
        self,
        embedding: list[float],
        k: int,
        filters: dict | None = None,
    ) -> list[VectorResult]:
        qdrant_filter = _build_filter(filters) if filters else None
        response = await self._client.query_points(
            collection_name=self._collection,
            query=embedding,
            limit=k,
            query_filter=qdrant_filter,
            with_payload=True,
        )
        return [
            VectorResult(
                id=str(r.id),
                content=r.payload.get("content", ""),
                metadata=r.payload,
                score=r.score,
            )
            for r in response.points
        ]

    async def upsert(
        self,
        id: str,
        embedding: list[float],
        content: str,
        metadata: dict,
    ) -> None:
        import uuid
        point_id = str(uuid.UUID(id))  # validate it's a valid UUID
        await self._client.upsert(
            collection_name=self._collection,
            points=[
                PointStruct(
                    id=point_id,
                    vector=embedding,
                    payload={"content": content, **metadata},
                )
            ],
        )

    async def delete(self, id: str) -> None:
        await self._client.delete(
            collection_name=self._collection,
            points_selector=PointIdsList(points=[id]),
        )


def _build_filter(filters: dict) -> Filter:
    conditions = []
    for key, value in filters.items():
        conditions.append(FieldCondition(key=key, match=MatchValue(value=value)))
    return Filter(must=conditions)
