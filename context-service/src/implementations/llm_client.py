"""
Custom LLM client for llama.cpp compatibility with Graphiti.

Issues addressed:
1. Graphiti's OpenAIClient uses the new OpenAI Responses API (client.responses.parse)
   which llama.cpp does not support. We route through chat.completions instead.
2. Qwen3 models emit <think>...</think> blocks; we strip those before parsing.
3. With json_object mode the model sometimes uses wrong field names (e.g. "entity"
   instead of "name"). We post-process by reconciling returned keys against the
   Pydantic schema's required fields.
"""

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from graphiti_core.llm_client.openai_client import LLMConfig, OpenAIClient
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel

logger = logging.getLogger(__name__)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _clean_llm_output(text: str) -> str:
    """Strip Qwen3 thinking blocks and markdown code fences, return raw JSON."""
    # Remove thinking blocks (including unclosed ones)
    text = _THINK_RE.sub("", text)
    text = re.sub(r"<think>.*", "", text, flags=re.DOTALL)
    # Extract content from markdown code fences if present
    fence_match = _CODE_FENCE_RE.search(text)
    if fence_match:
        text = fence_match.group(1)
    return text.strip()


def _coerce_to_schema(data: Any, schema: dict) -> Any:
    """
    Best-effort coerce parsed JSON to match a JSON Schema.

    Handles two common model mistakes:
    - Returning a bare array instead of {"wrapper_field": [...]}
    - Using wrong field names for object properties (e.g. "entity" vs "name")
    """
    props = schema.get("properties", {})

    if isinstance(data, list):
        # Wrap in the first array-typed property
        array_fields = [k for k, v in props.items() if v.get("type") == "array"]
        if array_fields:
            data = {array_fields[0]: data}

    if not isinstance(data, dict):
        return data

    result = {}
    remaining_model_keys = set(props.keys())

    # Pass through keys that already match the schema
    for k, v in data.items():
        if k in props:
            result[k] = v
            remaining_model_keys.discard(k)

    # Try to map leftover response keys to leftover schema keys by position/similarity
    leftover_response_keys = [k for k in data if k not in result]
    remaining_model_keys = list(remaining_model_keys)

    for response_key, schema_key in zip(leftover_response_keys, remaining_model_keys):
        result[schema_key] = data[response_key]

    # Recurse into array items if schema has $defs
    defs = schema.get("$defs", {})
    for field_name, field_schema in props.items():
        if field_name not in result:
            continue
        # Resolve $ref for array items
        items_schema = field_schema.get("items", {})
        ref = items_schema.get("$ref", "")
        if ref and isinstance(result[field_name], list):
            def_name = ref.split("/")[-1]
            item_schema = defs.get(def_name, {})
            if item_schema:
                result[field_name] = [
                    _coerce_to_schema(item, item_schema)
                    for item in result[field_name]
                ]

    return result


@dataclass
class _MockStructuredResponse:
    """Mimics the shape that BaseOpenAIClient._handle_structured_response expects."""
    output_text: str
    usage: Any = None


@dataclass
class _Usage:
    input_tokens: int
    output_tokens: int


class LlamaCppLLMClient(OpenAIClient):
    """
    Drop-in replacement for OpenAIClient compatible with llama.cpp.

    - Routes structured completions through chat.completions (json_object mode).
    - Strips Qwen3 thinking blocks from all responses.
    - Post-processes JSON to fix field name mismatches against the Pydantic schema.
    """

    def __init__(self, config: LLMConfig | None = None, **kwargs):
        super().__init__(config=config, **kwargs)
        if config is None:
            config = LLMConfig()
        self.client = AsyncOpenAI(api_key=config.api_key, base_url=config.base_url)

    async def _create_structured_completion(
        self,
        model: str,
        messages: list[ChatCompletionMessageParam],
        temperature: float | None,
        max_tokens: int,
        response_model: type[BaseModel],
        reasoning: str | None = None,
        verbosity: str | None = None,
    ) -> _MockStructuredResponse:
        """Structured completion with field-name coercion."""
        response = await self.client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )

        raw = response.choices[0].message.content or ""
        # Strip thinking blocks; also handle unclosed <think> tags (truncated responses)
        content = _clean_llm_output(raw)
        # If an unclosed <think> block remains, strip everything from <think> onward
        content = re.sub(r"<think>.*", "", content, flags=re.DOTALL).strip()
        content = content or "{}"

        logger.info("LlamaCppLLMClient structured [%s]: raw=%d chars, content=%r",
                    response_model.__name__, len(raw), content[:200])

        # Coerce to match the Pydantic schema
        try:
            data = json.loads(content)
            schema = response_model.model_json_schema()
            coerced = _coerce_to_schema(data, schema)
            content = json.dumps(coerced)
        except (json.JSONDecodeError, Exception) as e:
            logger.warning("LlamaCppLLMClient: coercion failed for %s: %s raw=%r",
                           response_model.__name__, e, raw[:200])

        usage = None
        if response.usage:
            usage = _Usage(
                input_tokens=response.usage.prompt_tokens or 0,
                output_tokens=response.usage.completion_tokens or 0,
            )

        return _MockStructuredResponse(output_text=content, usage=usage)

    async def _create_completion(
        self,
        model: str,
        messages: list[ChatCompletionMessageParam],
        temperature: float | None,
        max_tokens: int,
        response_model: type[BaseModel] | None = None,
        reasoning: str | None = None,
        verbosity: str | None = None,
    ):
        """Regular JSON completion — strip thinking blocks before returning."""
        response = await self.client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )

        raw = response.choices[0].message.content or "{}"
        cleaned = _clean_llm_output(raw) or "{}"
        response.choices[0].message.content = cleaned
        return response
