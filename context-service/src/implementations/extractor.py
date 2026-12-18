import json
import logging

import httpx

from ..models import ExtractedMemoryItem

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = """\
You are a memory extraction assistant. Given a conversation between an AI agent and its tools, extract key learnings as structured memories.

Extract memories for:
- Facts discovered about the codebase (type: fact)
- Decisions made and their rationale (type: decision)
- Patterns observed in the code or process (type: pattern)
- Lessons learned from success or failure (type: lesson)

Rules:
- Only extract memories that would be useful to a future agent working on the same project
- Do not extract generic programming advice — only project-specific insights
- Confidence should reflect how certain you are the memory is accurate and useful

Return ONLY a valid JSON array. Each item must have:
  content: string (the memory, written as a useful future reference)
  type: one of: fact, decision, pattern, lesson
  confidence: float between 0.0 and 1.0

Conversation:
{conversation}

Outcome: {outcome}

JSON array:"""


class LlamaCppExtractor:
    """Extracts structured memories from agent conversations via llama.cpp."""

    def __init__(self, *, base_url: str, model: str, max_memories: int = 10):
        self._base_url = base_url
        self._model = model
        self._max_memories = max_memories

    async def extract_memories(
        self,
        conversation: str,
        result: dict,
        metadata: dict,
    ) -> list[ExtractedMemoryItem]:
        outcome = _format_outcome(result)
        prompt = EXTRACTION_PROMPT.format(
            conversation=conversation[:6000],  # guard against very long conversations
            outcome=outcome,
        )

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{self._base_url}/v1/chat/completions",
                json={
                    "model": self._model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.1,
                    "max_tokens": 1024,
                },
            )
            response.raise_for_status()

        content = response.json()["choices"][0]["message"]["content"].strip()
        return _parse_extraction(content, self._max_memories)


def _format_outcome(result: dict) -> str:
    status = result.get("status", "unknown")
    parts = [f"Status: {status}"]
    if files := result.get("files_changed"):
        parts.append(f"Files changed: {', '.join(files)}")
    if result.get("gate_passed") is not None:
        parts.append(f"Gate passed: {result['gate_passed']}")
    if retries := result.get("retries"):
        parts.append(f"Retries: {retries}")
    return " | ".join(parts)


def _parse_extraction(raw: str, max_items: int) -> list[ExtractedMemoryItem]:
    # Strip markdown code fences if present
    if "```" in raw:
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]

    try:
        items = json.loads(raw.strip())
    except json.JSONDecodeError:
        logger.warning("Failed to parse extraction JSON: %s", raw[:200])
        return []

    if not isinstance(items, list):
        return []

    memories = []
    valid_types = {"fact", "decision", "pattern", "lesson"}
    for item in items[:max_items]:
        if not isinstance(item, dict) or "content" not in item:
            continue
        memory_type = item.get("type", "fact")
        if memory_type not in valid_types:
            memory_type = "fact"
        memories.append(ExtractedMemoryItem(
            content=str(item["content"]),
            type=memory_type,
            confidence=float(item.get("confidence", 0.8)),
        ))
    return memories
