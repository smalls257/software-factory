"""Which routes the sweep reads: static lists, OpenAPI discovery and entity detail routes taken from list responses.

Violation prevented: Paper Tiger. Sweeping only list routes misses the detail routes where a secret leaks.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from typing import Callable

Fetch = Callable[[str, str, dict], "tuple[int, str]"]
# The orchestrator publishes no OpenAPI document, so its routes are listed here; add more with --extra-route.
ORCHESTRATOR_ROUTES = (
    "/api/tasks", "/api/projects", "/api/runs", "/api/attention", "/api/settings/github-auth",
    "/api/settings/platform", "/api/settings/helper", "/api/github/status", "/api/workers/readiness",
)
# Entity collections whose first ids are swept through their detail routes ({id} is replaced per entity).
ORCHESTRATOR_DETAIL_TEMPLATES = {
    "/api/runs": ("/api/runs/{id}", "/api/runs/{id}/output", "/api/runs/{id}/events", "/api/runs/{id}/cycles"),
    "/api/tasks": ("/api/tasks/{id}",),
    "/api/projects": ("/api/projects/{id}",),
}
CONTEXT_COLLECTIONS = ("providers", "mcp-servers", "agent-definitions", "loops", "pins")
UI_ROUTES = ("/", "/api/settings/github-auth", "/context-api/providers")
DETAIL_ID_LIMIT = 10
LIST_KEYS = ("items", "data", "results")
# Too short to be a credential; matching them would flag every response (the keyless placeholder is "local").
def entity_ids(body: str) -> list[str]:
    try:
        document = json.loads(body)
    except json.JSONDecodeError:
        return []
    if isinstance(document, dict):
        document = next((document[key] for key in LIST_KEYS if isinstance(document.get(key), list)), [])
    entities = [entry for entry in document if isinstance(entry, dict) and entry.get("id") is not None]
    return [str(entry["id"]) for entry in entities[:DETAIL_ID_LIMIT]]


def detail_routes(base_url: str, headers: dict, fetch: Fetch, templates: dict) -> tuple:
    routes: list[str] = []
    for collection, collection_templates in templates.items():
        _, body = fetch("GET", base_url + collection, headers)
        for entity_id in entity_ids(body):
            quoted = urllib.parse.quote(entity_id, safe="")
            routes += [template.replace("{id}", quoted) for template in collection_templates]
    return tuple(routes)


def get_routes_from_openapi(document: dict) -> tuple:
    return tuple(path for path, verbs in document.get("paths", {}).items() if "get" in verbs and "{" not in path)


def context_detail_templates(document: dict) -> dict:
    paths = [path for path, verbs in document.get("paths", {}).items() if "get" in verbs]
    templates = {}
    for collection in get_routes_from_openapi(document):
        if collection.rsplit("/", 1)[-1] in CONTEXT_COLLECTIONS:
            detail = re.compile(re.escape(collection) + r"/\{[^}/]+\}")
            templates[collection] = tuple(re.sub(r"\{[^}]+\}", "{id}", path) for path in paths if detail.fullmatch(path))
    return templates


def context_openapi(context_url: str, headers: dict, fetch: Fetch) -> dict:
    status, body = fetch("GET", context_url + "/openapi.json", headers)
    if status != 200:
        raise SystemExit(f"context-service OpenAPI unavailable (HTTP {status}); cannot enumerate its routes")
    return json.loads(body)
