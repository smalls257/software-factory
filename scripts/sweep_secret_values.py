#!/usr/bin/env python3
"""Live check: no HTTP response from the control plane contains a worker secret value.

Violation prevented: Leaky Narrative. Every read path has to remember to mask a secret, and one
forgot (F-08). This sweep reads the real values from the worker's secrets file on THIS machine,
walks the GET routes of each service, and reports the NAME of any secret found in a body. It never
prints a value, and the services never see one.

Usage:
  sweep_secret_values.py --secrets-file ~/.software-factory/worker-secrets.env \
      --orchestrator http://localhost:5085 --context http://localhost:8090 --ui http://localhost:3000
API keys come from ORCHESTRATOR_API_KEY and CONTEXT_SERVICE_API_KEY in the environment.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

Fetch = Callable[[str, str, dict], "tuple[int, str]"]
# The orchestrator publishes no OpenAPI document, so its routes are listed here; add more with --extra-route.
ORCHESTRATOR_ROUTES = (
    "/api/tasks", "/api/projects", "/api/runs", "/api/attention", "/api/settings/github-auth",
    "/api/settings/platform", "/api/settings/helper", "/api/github/status", "/api/workers/readiness",
)
UI_ROUTES = ("/", "/api/settings/github-auth", "/context-api/providers")
# Too short to be a credential; matching them would flag every response (the keyless placeholder is "local").
MIN_VALUE_LENGTH = 8


@dataclass(frozen=True)
class Target:
    name: str
    base_url: str
    headers: dict
    routes: tuple


@dataclass
class SweepResult:
    responses: int = 0
    leaks: list = field(default_factory=list)


def parse_secrets_file(text: str) -> dict[str, str]:
    secrets: dict[str, str] = {}
    for line in text.splitlines():
        name, separator, value = line.partition("=")
        if separator and not name.lstrip().startswith("#"):
            secrets[name.strip().lower()] = value.strip().strip("'\"")
    return secrets


def leaked_names(secrets: dict[str, str], body: str) -> list[str]:
    return [name for name, value in secrets.items() if len(value) >= MIN_VALUE_LENGTH and value in body]


def sweep_target(target: Target, secrets: dict[str, str], fetch: Fetch) -> SweepResult:
    result = SweepResult()
    for route in target.routes:
        _, body = fetch("GET", target.base_url + route, target.headers)
        result.responses += 1
        result.leaks += [(route, name) for name in leaked_names(secrets, body)]
    return result


def get_routes_from_openapi(document: dict) -> tuple:
    return tuple(path for path, verbs in document.get("paths", {}).items() if "get" in verbs and "{" not in path)


def registry_token_route_is_gone(orchestrator_url: str, headers: dict, fetch: Fetch) -> bool:
    status, _ = fetch("POST", orchestrator_url + "/api/github/registry-token", headers)
    return status == 404


def report_lines(results: list[SweepResult], secret_count: int) -> list[str]:
    leaks = [leak for result in results for leak in result.leaks]
    if leaks:
        return [f"LEAK {route} contains {name}" for route, name in leaks]
    total = sum(result.responses for result in results)
    return [f"OK: {total} responses, 0 contained any of {secret_count} secret values"]


def http_fetch(method: str, url: str, headers: dict) -> tuple[int, str]:
    data = b"{}" if method == "POST" else None
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - operator-supplied local URLs
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")


def context_routes(context_url: str, headers: dict, fetch: Fetch) -> tuple:
    status, body = fetch("GET", context_url + "/openapi.json", headers)
    if status != 200:
        raise SystemExit(f"context-service OpenAPI unavailable (HTTP {status}); cannot enumerate its routes")
    return get_routes_from_openapi(json.loads(body))


def build_targets(args: argparse.Namespace, fetch: Fetch) -> list[Target]:
    orch_headers = {"X-Api-Key": os.environ.get("ORCHESTRATOR_API_KEY", "")}
    ctx_headers = {"X-Api-Key": os.environ.get("CONTEXT_SERVICE_API_KEY", "")}
    extra = tuple(args.extra_route)
    return [
        Target("orchestrator", args.orchestrator, orch_headers, ORCHESTRATOR_ROUTES + extra),
        Target("context-service", args.context, ctx_headers, context_routes(args.context, ctx_headers, fetch)),
        Target("ui", args.ui, {}, UI_ROUTES),
    ]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--secrets-file", type=Path, required=True)
    parser.add_argument("--orchestrator", required=True)
    parser.add_argument("--context", required=True)
    parser.add_argument("--ui", required=True)
    parser.add_argument("--extra-route", action="append", default=[])
    return parser.parse_args(argv)


def main(argv: list[str], fetch: Fetch = http_fetch) -> int:
    args = parse_args(argv)
    secrets = parse_secrets_file(args.secrets_file.expanduser().read_text())
    results = [sweep_target(target, secrets, fetch) for target in build_targets(args, fetch)]
    print("\n".join(report_lines(results, len(secrets))))
    orch_headers = {"X-Api-Key": os.environ.get("ORCHESTRATOR_API_KEY", "")}
    gone = registry_token_route_is_gone(args.orchestrator, orch_headers, fetch)
    if not gone:
        print("LEAK /api/github/registry-token still answers (expected 404)")
    return 1 if (not gone or any(r.leaks for r in results)) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
