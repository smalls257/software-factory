import logging

import httpx

logger = logging.getLogger(__name__)


class LlamaCppEmbedder:
    """Generates embeddings via llama.cpp's OpenAI-compatible /v1/embeddings endpoint."""

    def __init__(self, *, base_url: str, model: str, connect_timeout: float = 2.5):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=connect_timeout),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def embed(self, text: str) -> list[float]:
        results = await self.embed_batch([text])
        return results[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        logger.debug(
            "embed_batch: entry",
            extra={"model": self._model, "batch_size": len(texts)},
        )
        try:
            response = await self._client.post(
                f"{self._base_url}/v1/embeddings",
                json={"input": texts, "model": self._model},
            )
            response.raise_for_status()
            data = response.json()
            items = sorted(data["data"], key=lambda x: x["index"])
            return [item["embedding"] for item in items]
        except httpx.HTTPError:
            logger.error(
                "embed_batch: request failed",
                extra={"model": self._model, "batch_size": len(texts)},
                exc_info=True,
            )
            raise
