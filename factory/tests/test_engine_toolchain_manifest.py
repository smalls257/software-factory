"""Violation prevented: Silent Fallback. A manifest that is wrong must say how, not read as empty."""
import json

import pytest

from factory.engines.toolchain import parse_manifest, support_from_manifest_text
from factory.result import Err, Ok

_ENTRY = {"version": "1", "home": "/h", "artifact_root": "/h/a", "mcp_adapter": "/h/m.ts"}
_DOC = {"schema": 1, "analysis_python": "/usr/bin/python3", "engines": {"pi": _ENTRY}}


def test_a_valid_manifest_parses_into_toolchains():
    match parse_manifest(json.dumps(_DOC)):
        case Ok(manifest):
            assert manifest.engines["pi"].mcp_adapter == "/h/m.ts"
            assert manifest.analysis_python == "/usr/bin/python3"
        case Err(error):
            pytest.fail(error)


@pytest.mark.parametrize("text,fragment", [
    ("not json", "not valid JSON"),
    ("[]", "must be a JSON object"),
    (json.dumps({**_DOC, "schema": 2}), "schema 2"),
    (json.dumps({**_DOC, "analysis_python": ""}), "analysis_python"),
    (json.dumps({**_DOC, "engines": {"mystery": _ENTRY}}), "unknown engine 'mystery'"),
    (json.dumps({**_DOC, "engines": {"pi": {"version": "1"}}}), "missing"),
])
def test_a_bad_manifest_is_an_err_naming_the_defect(text, fragment):
    result = parse_manifest(text)
    assert isinstance(result, Err) and fragment in result.error


def test_support_carries_its_source_into_refusals():
    result = support_from_manifest_text("sandbox image X", "nope")
    assert isinstance(result, Err) and result.error.startswith("sandbox image X:")
