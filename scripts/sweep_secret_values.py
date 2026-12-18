#!/usr/bin/env python3
"""Live check: no HTTP response from the control plane contains a worker secret value.

Violation prevented: Leaky Narrative. Every read path has to remember to mask a secret, and one
forgot (F-08). This sweep reads the real values from the worker's secrets file on THIS machine,
walks the GET routes of each service, and reports the NAME of any secret found in a body. It never
prints a value, and the services never see one.

Usage:
  sweep_secret_values.py --secrets-file ~/.software-factory/worker-secrets.env \
      --orchestrator http://localhost:5085 --context http://localhost:8090 --ui http://localhost:3000
API keys come from ORCHESTRATOR_API_KEY and CONTEXT_SERVICE_API_KEY in the environment and are required:
without them every protected route answers 401 and the sweep would pass having read nothing.
--env-file (repeatable; defaults to the repo's .env and factory/.env when present) adds more secret values to hunt.
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

# Run as a script, sys.path[0] is already this directory; the tests load the file by path and need it added.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _sweep_routes import (  # noqa: E402,F401
    CONTEXT_COLLECTIONS, DETAIL_ID_LIMIT, ORCHESTRATOR_DETAIL_TEMPLATES, ORCHESTRATOR_ROUTES, UI_ROUTES, Fetch,
    context_detail_templates, context_openapi, detail_routes, entity_ids, get_routes_from_openapi,
)
from _sweep_sources import (  # noqa: E402,F401
    API_KEY_VARIABLES, DEFAULT_ENV_FILES, MIN_VALUE_LENGTH, api_key_secrets, collect_secrets, is_placeholder,
    leaked_names, parse_secrets_file, read_env_file_secrets, require_api_keys,
)


@dataclass(frozen=True)
class Target:
    name: str
    base_url: str
    headers: dict
    routes: tuple
    keyed: bool = True  # the UI proxy sends no key, so its 401s are not a missing-key symptom


@dataclass
class SweepResult:
    responses: int = 0  # 2xx only: a 401 read nothing, so it proves nothing
    leaks: list = field(default_factory=list)
    statuses: Counter = field(default_factory=Counter)
    target: str = ""
    keyed: bool = True


def sweep_target(target: Target, secrets: dict[str, str], fetch: Fetch) -> SweepResult:
    result = SweepResult(target=target.name, keyed=target.keyed)
    for route in target.routes:
        status, body = fetch("GET", target.base_url + route, target.headers)
        result.statuses[status] += 1
        result.responses += 1 if 200 <= status < 300 else 0
        result.leaks += [(route, name) for name in leaked_names(secrets, body)]
    return result


def registry_token_route_status(orchestrator_url: str, headers: dict, fetch: Fetch) -> int:
    status, _ = fetch("POST", orchestrator_url + "/api/github/registry-token", headers)
    return status


def registry_token_lines(status: int, orchestrator_was_read: bool) -> list[str]:
    if not orchestrator_was_read:
        return ["registry-token check skipped: no authenticated orchestrator request succeeded"]
    if status in (401, 403):
        return [f"registry-token check INCONCLUSIVE: orchestrator answered {status} (key rejected, not a live route)"]
    if status != 404:
        return [f"LEAK /api/github/registry-token still answers (HTTP {status}, expected 404)"]
    return []


def unreadable_lines(results: list[SweepResult]) -> list[str]:
    lines = []
    for result in results:
        rejected = result.statuses[401] + result.statuses[403]
        if result.responses == 0 or (result.keyed and rejected > result.responses):
            failures = ", ".join(f"{count} x {status}" for status, count in sorted(result.statuses.items())
                                 if not 200 <= status < 300)
            lines.append(f"{result.target}: sweep could not read the API ({failures or 'no responses'})")
    return lines


def status_lines(results: list[SweepResult]) -> list[str]:
    return [f"{result.target}: {result.responses} read; statuses "
            + (", ".join(f"{status} x {count}" for status, count in sorted(result.statuses.items())) or "none")
            for result in results]


def report_lines(results: list[SweepResult], secret_count: int) -> list[str]:
    leaks = [leak for result in results for leak in result.leaks]
    if leaks:
        return [f"LEAK {route} contains {name}" for route, name in leaks]
    total = sum(result.responses for result in results)
    return [f"OK: {total} responses (2xx), 0 contained any of {secret_count} secret values"]


def http_fetch(method: str, url: str, headers: dict) -> tuple[int, str]:
    data = b"{}" if method == "POST" else None
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - operator-supplied local URLs
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")


def build_targets(args: argparse.Namespace, env: dict, fetch: Fetch) -> list[Target]:
    orch_headers = {"X-Api-Key": env["ORCHESTRATOR_API_KEY"]}
    ctx_headers = {"X-Api-Key": env["CONTEXT_SERVICE_API_KEY"]}
    document = context_openapi(args.context, ctx_headers, fetch)
    orch_routes = ORCHESTRATOR_ROUTES + tuple(args.extra_route)
    orch_routes += detail_routes(args.orchestrator, orch_headers, fetch, ORCHESTRATOR_DETAIL_TEMPLATES)
    ctx_routes = get_routes_from_openapi(document)
    ctx_routes += detail_routes(args.context, ctx_headers, fetch, context_detail_templates(document))
    return [
        Target("orchestrator", args.orchestrator, orch_headers, orch_routes),
        Target("context-service", args.context, ctx_headers, ctx_routes),
        Target("ui", args.ui, {}, UI_ROUTES, keyed=False),
    ]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--secrets-file", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, action="append", default=[])
    parser.add_argument("--orchestrator", required=True)
    parser.add_argument("--context", required=True)
    parser.add_argument("--ui", required=True)
    parser.add_argument("--extra-route", action="append", default=[])
    return parser.parse_args(argv)


def main(argv: list[str], fetch: Fetch = http_fetch) -> int:
    args = parse_args(argv)
    require_api_keys(os.environ)
    secrets = collect_secrets(args, os.environ)
    results = [sweep_target(target, secrets, fetch) for target in build_targets(args, os.environ, fetch)]
    orchestrator_headers = {"X-Api-Key": os.environ["ORCHESTRATOR_API_KEY"]}
    token_status = registry_token_route_status(args.orchestrator, orchestrator_headers, fetch)
    problems = unreadable_lines(results) + registry_token_lines(token_status, results[0].responses > 0)
    return print_verdict(results, len(secrets), problems)


def print_verdict(results: list[SweepResult], secret_count: int, problems: list[str]) -> int:
    has_leaks = any(result.leaks for result in results)
    lines = status_lines(results) + problems
    if has_leaks or not problems:
        lines += report_lines(results, secret_count)
    print("\n".join(lines))
    return 1 if (has_leaks or problems) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
