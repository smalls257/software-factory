#!/usr/bin/env python3
"""Pure-stdlib stdio MCP submit-tool server: the one place a role's report is validated and written.

Violations prevented: Distributed Monolith (two hand-kept submit implementations, one per engine,
drifting apart: F6/F7 in the design) and Silent Fallback (a schema this server cannot enforce
being quietly accepted, or a second report overwriting the first). Target repositories'
devcontainers do not install `/opt/factory_pkg` or third-party packages, so this file imports the
standard library only and is copied into any sandbox as is (see `factory.engines.submit_staging`).

Contract (design 4.4): the tool is listed under exactly FACTORY_SUBMIT_TOOL_NAME with
FACTORY_SUBMIT_DESCRIPTION; a valid call writes FACTORY_OUTPUT_FILE atomically; an invalid call
names the field and writes nothing; a second call is rejected and the first report is kept.
"""

from __future__ import annotations

import argparse, json, os, sys, tempfile
from dataclasses import dataclass
from typing import Any

DEFAULT_PROTOCOL_VERSION = "2024-11-05"
# Keywords this validator enforces. Anything else would be accepted silently, so it is refused.
ENFORCED_KEYWORDS = frozenset({"type", "required", "enum", "const", "maxLength", "minLength", "minimum",
                               "items", "properties", "anyOf"})
ANNOTATION_KEYWORDS = frozenset({"title", "description", "default", "examples"})
_TYPE_CHECKS = {
    "object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str), "null": lambda v: v is None,
    "boolean": lambda v: isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
}


@dataclass(frozen=True)
class SubmitConfig:
    tool_name: str
    schema: dict[str, Any]
    output_file: str
    description: str


class UnsupportedSchema(ValueError):
    """The schema uses a keyword this server cannot enforce."""


def unsupported_keywords(schema: Any, path: str = "$") -> list[str]:
    """Every `path: keyword` in `schema` outside the enforced and annotation sets."""
    if isinstance(schema, list):
        return [found for i, sub in enumerate(schema) for found in unsupported_keywords(sub, f"{path}[{i}]")]
    if not isinstance(schema, dict):
        return []
    found = [f"{path}: {key}" for key in schema if key not in ENFORCED_KEYWORDS | ANNOTATION_KEYWORDS]
    for key, sub in schema.items():
        if key == "properties" and isinstance(sub, dict):
            found += [f for name, prop in sub.items() for f in unsupported_keywords(prop, f"{path}.{name}")]
        elif key in ("items", "anyOf"):
            found += unsupported_keywords(sub, f"{path}.{key}")
    return found


def _load_schema(raw: str) -> dict[str, Any]:
    if not raw.strip():
        raise UnsupportedSchema("FACTORY_SUBMIT_SCHEMA_JSON is empty: the submit tool needs the agent's declared fields")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise UnsupportedSchema("the submit schema must be a JSON object")
    if refused := unsupported_keywords(parsed):
        raise UnsupportedSchema(f"submit schema uses keywords this server cannot enforce: {'; '.join(refused)}")
    return {"type": "object", **parsed}


def _load_config(argv: list[str] | None = None) -> SubmitConfig:
    parser = argparse.ArgumentParser(add_help=False)
    for flag, var, default in (("tool-name", "FACTORY_SUBMIT_TOOL_NAME", ""), ("schema-json", "FACTORY_SUBMIT_SCHEMA_JSON", ""),
                               ("output-file", "FACTORY_OUTPUT_FILE", ""), ("description", "FACTORY_SUBMIT_DESCRIPTION", "")):
        parser.add_argument(f"--{flag}", default=os.environ.get(var, default))
    args, _ = parser.parse_known_args(argv)
    tool_name = args.tool_name.strip()
    if not tool_name:
        raise UnsupportedSchema("FACTORY_SUBMIT_TOOL_NAME is not set")
    description = args.description.strip() or f"Submit the final structured output for {tool_name}."
    return SubmitConfig(tool_name, _load_schema(args.schema_json), args.output_file.strip(), description)


def _matches_type(value: Any, declared: Any) -> bool:
    names = declared if isinstance(declared, list) else [declared]
    return any(_TYPE_CHECKS[name](value) for name in names if name in _TYPE_CHECKS)


def _check_scalar(value: Any, schema: dict[str, Any], path: str) -> str | None:
    if "type" in schema and not _matches_type(value, schema["type"]):
        return f"field '{path}' must be of type {schema['type']}, got {type(value).__name__}"
    if "enum" in schema and value not in schema["enum"]:
        return f"field '{path}' value {value!r} not in allowed {schema['enum']}"
    if "const" in schema and value != schema["const"]:
        return f"field '{path}' must equal {schema['const']!r}"
    return _check_bounds(value, schema, path)


def _check_bounds(value: Any, schema: dict[str, Any], path: str) -> str | None:
    if isinstance(value, str) and len(value) > schema.get("maxLength", len(value)):
        return f"field '{path}' is longer than maxLength {schema['maxLength']}"
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        return f"field '{path}' is shorter than minLength {schema['minLength']}"
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value < schema.get("minimum", value):
        return f"field '{path}' is below minimum {schema['minimum']}"
    return None


def _check_value(value: Any, schema: dict[str, Any], path: str) -> str | None:
    if "anyOf" in schema and not any(_check_value(value, option, path) is None for option in schema["anyOf"]):
        return f"field '{path}' matches none of the allowed shapes"
    if error := _check_scalar(value, schema, path):
        return error
    if isinstance(value, dict):
        return _check_object(value, schema, path)
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        return next((e for i, item in enumerate(value) if (e := _check_value(item, schema["items"], f"{path}[{i}]"))), None)
    return None


def _check_object(value: dict[str, Any], schema: dict[str, Any], path: str) -> str | None:
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    missing = [key for key in schema.get("required") or [] if key not in value or (value[key] is None and not _allows_null(props.get(key)))]
    if missing:
        return f"missing required field(s): {', '.join(missing)}"
    prefix = f"{path}." if path else ""
    return next((e for key, prop in props.items() if key in value and isinstance(prop, dict)
                 and (e := _check_value(value[key], prop, f"{prefix}{key}"))), None)


def _allows_null(prop_schema: Any) -> bool:
    if not isinstance(prop_schema, dict):
        return True
    return _matches_type(None, prop_schema.get("type", "null")) or any(
        isinstance(opt, dict) and _matches_type(None, opt.get("type", [])) for opt in prop_schema.get("anyOf") or [])


def _validate_arguments(arguments: Any, schema: dict[str, Any]) -> str | None:
    if not isinstance(arguments, dict) or not arguments:
        return "tool arguments must be a non-empty JSON object"
    return _check_value(arguments, schema, "")


def _atomic_write_json(output_file: str, payload: dict[str, Any]) -> None:
    parent = os.path.dirname(os.path.abspath(output_file)) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".submit-", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, output_file)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


class Submission:
    """Whether this server process has already accepted its one report."""

    def __init__(self) -> None:
        self.accepted = False


def _tool_result(text: str, *, is_error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _call_submit_tool(params: dict[str, Any], config: SubmitConfig, submission: Submission) -> dict[str, Any]:
    called = str(params.get("name") or "")
    if called != config.tool_name:
        return _tool_result(f"unknown tool {called!r}; expected {config.tool_name!r}", is_error=True)
    if not config.output_file:
        return _tool_result("FACTORY_OUTPUT_FILE is not configured", is_error=True)
    if submission.accepted:
        return _tool_result(f"{config.tool_name} was already submitted; the first report is kept. Stop calling tools.", is_error=True)
    arguments = params.get("arguments")
    if error := _validate_arguments(arguments, config.schema):
        return _tool_result(f"validation error for {config.tool_name}: {error}", is_error=True)
    _atomic_write_json(config.output_file, arguments)
    submission.accepted = True
    return _tool_result(f"Submitted {config.tool_name} report to {config.output_file}. Task output recorded; stop calling tools.")


def _initialize_result(params: dict[str, Any]) -> dict[str, Any]:
    version = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
    return {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": "factory-role-submit", "version": "1.0.0"}}


def _tools_list_result(config: SubmitConfig) -> dict[str, Any]:
    return {"tools": [{"name": config.tool_name, "description": config.description, "inputSchema": config.schema}]}


def _dispatch_request(req: dict[str, Any], config: SubmitConfig, submission: Submission) -> dict[str, Any] | None:
    method = str(req.get("method") or "")
    if "id" not in req or method.startswith("notifications/"):
        return None
    params = req.get("params") if isinstance(req.get("params"), dict) else {}
    handlers = {
        "initialize": lambda: _initialize_result(params), "ping": lambda: {},
        "tools/list": lambda: _tools_list_result(config),
        "tools/call": lambda: _call_submit_tool(params, config, submission),
    }
    if method in handlers:
        return {"jsonrpc": "2.0", "id": req["id"], "result": handlers[method]()}
    return {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve_stdio(stdin=None, stdout=None, argv: list[str] | None = None) -> int:
    config, submission = _load_config(argv), Submission()
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        response = _dispatch_request(json.loads(line), config, submission)
        if response is not None:
            out_stream.write(json.dumps(response) + "\n")
            out_stream.flush()
    return 0


def main() -> int:
    try:
        return serve_stdio()
    except UnsupportedSchema as exc:
        # Refuse to start rather than advertise a tool whose schema cannot be enforced.
        print(f"role_submit_mcp: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
