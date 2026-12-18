"""Read a sandbox's engine toolchain manifest (design D7).

Violation prevented: Silent Fallback. A manifest that is malformed, or that names an engine the
worker does not know, is an `Err` that names the problem; it is never read as "declares nothing"
or patched with a default, because a guessed toolchain path fails later and far from its cause.
Pure: no I/O, so the same parser serves the image label, the file in the image, and the tests.
"""

from __future__ import annotations

import json
from typing import Any

from factory.engines.types import (
    ENGINE_NAMES,
    EngineSupport,
    EngineToolchain,
    ToolchainManifest,
)
from factory.result import Err, Ok, Result

# The image label and the file inside the image carry the same JSON document.
ENGINES_LABEL = "factory.engines"
MANIFEST_PATH = "/etc/factory/engines.json"
SUPPORTED_SCHEMA = 1
_REQUIRED_TOOLCHAIN_KEYS = ("version", "home", "artifact_root")


def parse_manifest(text: str) -> Result[ToolchainManifest]:
    """The manifest in `text`, or an Err that says which part is wrong."""
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        return Err(f"engine manifest is not valid JSON: {exc}")
    if not isinstance(document, dict):
        return Err("engine manifest must be a JSON object")
    return _manifest_from_document(document)


def _manifest_from_document(document: dict[str, Any]) -> Result[ToolchainManifest]:
    if document.get("schema") != SUPPORTED_SCHEMA:
        return Err(f"engine manifest schema {document.get('schema')!r} is not supported (expected {SUPPORTED_SCHEMA})")
    analysis_python = document.get("analysis_python")
    if not isinstance(analysis_python, str) or not analysis_python:
        return Err("engine manifest is missing 'analysis_python'")
    engines = _toolchains_from(document.get("engines"))
    if isinstance(engines, Err):
        return engines
    return Ok(ToolchainManifest(SUPPORTED_SCHEMA, analysis_python, engines.value))


def _toolchains_from(raw: Any) -> Result[dict[str, EngineToolchain]]:
    if not isinstance(raw, dict):
        return Err("engine manifest 'engines' must be an object")
    toolchains: dict[str, EngineToolchain] = {}
    for name, entry in raw.items():
        built = _toolchain_from(name, entry)
        if isinstance(built, Err):
            return built
        toolchains[name] = built.value
    return Ok(toolchains)


def _toolchain_from(name: str, entry: Any) -> Result[EngineToolchain]:
    if name not in ENGINE_NAMES:
        return Err(f"engine manifest names unknown engine {name!r}; known engines are {list(ENGINE_NAMES)}")
    if not isinstance(entry, dict):
        return Err(f"engine manifest entry for {name!r} must be an object")
    missing = [key for key in _REQUIRED_TOOLCHAIN_KEYS if not isinstance(entry.get(key), str) or not entry[key]]
    if missing:
        return Err(f"engine manifest entry for {name!r} is missing {missing}")
    return Ok(EngineToolchain(
        version=entry["version"], home=entry["home"], artifact_root=entry["artifact_root"],
        mcp_adapter=entry.get("mcp_adapter"),
    ))


def support_from_manifest_text(source: str, text: str) -> Result[EngineSupport]:
    """What a sandbox can run, from the manifest text it declares; `source` names it in refusals."""
    match parse_manifest(text):
        case Ok(manifest):
            return Ok(EngineSupport(source=source, toolchains=dict(manifest.engines)))
        case Err(error):
            return Err(f"{source}: {error}")

