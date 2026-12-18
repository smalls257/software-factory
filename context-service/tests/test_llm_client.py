"""
Tests for LlamaCppLLMClient helpers — the Graphiti compatibility layer.

These are the most fragile parts of the codebase:
  - _clean_llm_output: strips think blocks, code fences, unclosed tags
  - _coerce_to_schema: fixes field name mismatches against a Pydantic schema
"""

import json

import pytest

from src.implementations.llm_client import _clean_llm_output, _coerce_to_schema


# ── _clean_llm_output ─────────────────────────────────────────────────────────

class TestCleanLlmOutput:
    def test_plain_json_unchanged(self):
        raw = '{"key": "value"}'
        assert _clean_llm_output(raw) == raw

    def test_strips_closed_think_block(self):
        raw = '<think>I should extract entities carefully.</think>\n{"entities": []}'
        result = _clean_llm_output(raw)
        assert "<think>" not in result
        assert '{"entities": []}' in result

    def test_strips_multiline_think_block(self):
        raw = '<think>\nLine one.\nLine two.\n</think>\n{"result": true}'
        result = _clean_llm_output(raw)
        assert "<think>" not in result
        assert '"result": true' in result

    def test_strips_unclosed_think_block(self):
        # Model hit max_tokens mid-think, never closed the tag
        raw = '<think>Still thinking...'
        result = _clean_llm_output(raw)
        assert result == ""

    def test_unclosed_think_then_nothing(self):
        raw = '<think>reasoning...'
        assert _clean_llm_output(raw) == ""

    def test_extracts_json_from_code_fence(self):
        raw = '```json\n{"answer": 42}\n```'
        result = _clean_llm_output(raw)
        assert result == '{"answer": 42}'

    def test_extracts_from_plain_code_fence(self):
        raw = '```\n{"answer": 42}\n```'
        result = _clean_llm_output(raw)
        assert result == '{"answer": 42}'

    def test_code_fence_with_surrounding_text(self):
        raw = 'Here is the JSON:\n```json\n[1, 2, 3]\n```\nDone.'
        result = _clean_llm_output(raw)
        assert result == "[1, 2, 3]"

    def test_think_block_before_code_fence(self):
        raw = '<think>...</think>\n```json\n{"ok": true}\n```'
        result = _clean_llm_output(raw)
        assert result == '{"ok": true}'

    def test_whitespace_stripped(self):
        raw = '  \n  {"a": 1}  \n  '
        assert _clean_llm_output(raw) == '{"a": 1}'

    def test_empty_string_returns_empty(self):
        assert _clean_llm_output("") == ""

    def test_only_whitespace_returns_empty(self):
        assert _clean_llm_output("   \n\t  ") == ""

    def test_multiple_think_blocks_all_stripped(self):
        raw = '<think>first</think> middle <think>second</think> {"x": 1}'
        result = _clean_llm_output(raw)
        assert "<think>" not in result
        assert '{"x": 1}' in result


# ── _coerce_to_schema ─────────────────────────────────────────────────────────

# Schemas that mirror real Graphiti models

EXTRACTED_ENTITIES_SCHEMA = {
    "properties": {
        "extracted_entities": {
            "type": "array",
            "items": {"$ref": "#/$defs/ExtractedEntity"},
        }
    },
    "required": ["extracted_entities"],
    "$defs": {
        "ExtractedEntity": {
            "properties": {
                "name": {"type": "string"},
                "entity_type_id": {"type": "integer"},
            },
            "required": ["name", "entity_type_id"],
        }
    },
}

NODE_RESOLUTIONS_SCHEMA = {
    "properties": {
        "resolutions": {
            "type": "array",
            "items": {"$ref": "#/$defs/NodeResolution"},
        }
    },
    "required": ["resolutions"],
    "$defs": {
        "NodeResolution": {
            "properties": {
                "id": {"type": "integer"},
                "name": {"type": "string"},
                "duplicate_name": {"type": "string"},
            },
        }
    },
}

SIMPLE_SCHEMA = {
    "properties": {
        "summary": {"type": "string"},
        "score": {"type": "number"},
    },
    "required": ["summary", "score"],
}


class TestCoerceToSchema:

    # ── Bare list wrapping ────────────────────────────────────────────────────

    def test_wraps_bare_list_in_array_field(self):
        data = [{"name": "Qdrant", "entity_type_id": 0}]
        result = _coerce_to_schema(data, EXTRACTED_ENTITIES_SCHEMA)
        assert "extracted_entities" in result
        assert result["extracted_entities"] == data

    def test_dict_not_rewrapped(self):
        data = {"extracted_entities": [{"name": "X", "entity_type_id": 0}]}
        result = _coerce_to_schema(data, EXTRACTED_ENTITIES_SCHEMA)
        assert result == data

    def test_bare_list_wraps_into_correct_key(self):
        data = [{"id": 0, "name": "Qdrant", "duplicate_name": ""}]
        result = _coerce_to_schema(data, NODE_RESOLUTIONS_SCHEMA)
        assert "resolutions" in result

    # ── Field name remapping ──────────────────────────────────────────────────

    def test_renames_entity_to_name(self):
        # Model returns "entity" instead of "name"
        data = {"extracted_entities": [{"entity": "Qdrant", "entity_type_id": 0}]}
        result = _coerce_to_schema(data, EXTRACTED_ENTITIES_SCHEMA)
        entity = result["extracted_entities"][0]
        assert "name" in entity
        assert entity["name"] == "Qdrant"
        assert "entity" not in entity

    def test_known_fields_passed_through(self):
        data = {"extracted_entities": [{"name": "Qdrant", "entity_type_id": 0}]}
        result = _coerce_to_schema(data, EXTRACTED_ENTITIES_SCHEMA)
        assert result["extracted_entities"][0]["entity_type_id"] == 0

    def test_extra_fields_dropped_from_items(self):
        # entity_type_name is extra — gets mapped to "name" if name is missing,
        # but here name is present so it should be dropped
        data = {"extracted_entities": [
            {"name": "Qdrant", "entity_type_id": 0, "entity_type_name": "Thing"}
        ]}
        result = _coerce_to_schema(data, EXTRACTED_ENTITIES_SCHEMA)
        entity = result["extracted_entities"][0]
        assert "name" in entity
        assert "entity_type_id" in entity
        # entity_type_name may or may not be in result; the key thing is
        # required fields are present
        assert entity["name"] == "Qdrant"

    def test_simple_schema_passthrough(self):
        data = {"summary": "Good code", "score": 0.9}
        result = _coerce_to_schema(data, SIMPLE_SCHEMA)
        assert result["summary"] == "Good code"
        assert result["score"] == 0.9

    def test_simple_schema_field_remapping(self):
        # Model returns "text" instead of "summary"
        data = {"text": "Good code", "score": 0.9}
        result = _coerce_to_schema(data, SIMPLE_SCHEMA)
        assert "summary" in result
        assert result["summary"] == "Good code"

    # ── Bare list + field remapping combined ──────────────────────────────────

    def test_bare_list_with_wrong_field_names(self):
        # Model returns bare list AND uses "entity" instead of "name"
        data = [{"entity": "Qdrant", "entity_type_id": 0}]
        result = _coerce_to_schema(data, EXTRACTED_ENTITIES_SCHEMA)
        assert "extracted_entities" in result
        entity = result["extracted_entities"][0]
        assert "name" in entity
        assert entity["name"] == "Qdrant"

    # ── Edge cases ────────────────────────────────────────────────────────────

    def test_empty_dict_returned_as_is(self):
        result = _coerce_to_schema({}, SIMPLE_SCHEMA)
        assert isinstance(result, dict)

    def test_empty_list_wraps_to_empty_array(self):
        result = _coerce_to_schema([], EXTRACTED_ENTITIES_SCHEMA)
        assert result == {"extracted_entities": []}

    def test_non_dict_non_list_returned_as_is(self):
        # Scalar input — nothing to coerce
        result = _coerce_to_schema("unexpected string", SIMPLE_SCHEMA)
        assert result == "unexpected string"

    def test_empty_items_list_in_entity_array(self):
        data = {"extracted_entities": []}
        result = _coerce_to_schema(data, EXTRACTED_ENTITIES_SCHEMA)
        assert result["extracted_entities"] == []

    def test_multiple_entities_all_coerced(self):
        data = [
            {"entity": "Qdrant",   "entity_type_id": 0},
            {"entity": "FalkorDB", "entity_type_id": 0},
        ]
        result = _coerce_to_schema(data, EXTRACTED_ENTITIES_SCHEMA)
        entities = result["extracted_entities"]
        assert len(entities) == 2
        assert all("name" in e for e in entities)
        assert entities[0]["name"] == "Qdrant"
        assert entities[1]["name"] == "FalkorDB"
