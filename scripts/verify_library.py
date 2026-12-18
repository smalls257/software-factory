#!/usr/bin/env python3
"""Wave 0 exit test: is the starter library whole?

Binds to identity, not counts. A check of "22 actions" passes with the wrong 22,
so every action is compared by name and exact version against the manifests in
the repo, and every loop must resolve in a dry-run pin.

Usage: verify_library.py --base-url URL [--actions-dir DIR]
The service key is read from CONTEXT_SERVICE_API_KEY and is never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx

DEFAULT_ACTIONS_DIR = Path(__file__).resolve().parent.parent / "context-service" / "src" / "seed_data" / "actions"


def verify(client: httpx.Client, manifests: list[dict]) -> list[str]:
    """Return one failure message per problem; an empty list means the library is whole."""
    return [failure for _, failures in run_checks(client, manifests) for failure in failures]


def run_checks(client: httpx.Client, manifests: list[dict]) -> list[tuple[str, list[str]]]:
    loops, listing_failures = _list_loops(client)
    return [
        ("health", _check_health(client)),
        ("actions", _check_actions(client, manifests)),
        ("loops-present", listing_failures),
        ("loops-resolve", [f for loop in loops for f in _check_loop_pin(client, loop)]),
    ]


def _check_health(client: httpx.Client) -> list[str]:
    response = client.get("/health/library")
    status = response.json().get("status")
    return [] if status == "ok" else [f"/health/library status is {status!r} (HTTP {response.status_code}), expected 'ok'"]


def _check_actions(client: httpx.Client, manifests: list[dict]) -> list[str]:
    return [f for manifest in manifests for f in _check_action(client, manifest)]


def _check_action(client: httpx.Client, manifest: dict) -> list[str]:
    name, wanted = manifest["name"], manifest["version"]
    response = client.get(f"/api/catalog/nodes/{name}")
    if response.status_code != 200:
        return [f"action {name}: catalog returned HTTP {response.status_code}"]
    node = response.json()
    if node["version"] != wanted or not node.get("is_active"):
        return [f"action {name}: catalog has v{node['version']} active={node.get('is_active')}, manifest declares v{wanted}"]
    return []


def _list_loops(client: httpx.Client) -> tuple[list[dict], list[str]]:
    response = client.get("/loops")
    if response.status_code != 200:
        return [], [f"GET /loops returned HTTP {response.status_code}"]
    loops = response.json()
    return loops, [] if loops else ["GET /loops returned no loops"]


def _check_loop_pin(client: httpx.Client, loop: dict) -> list[str]:
    name, namespace = loop["name"], loop.get("namespace", "local")
    latest = client.get(f"/loops/{name}", params={"namespace": namespace})
    if latest.status_code != 200:
        return [f"loop {name}: could not read latest version (HTTP {latest.status_code})"]
    version = latest.json()
    body = {"loop": f"{name}@{version['version']}", "namespace": namespace, "params": _required_bindings(version.get("params"))}
    pin = client.post("/pins", params={"dry_run": "true"}, json=body)
    return [] if pin.status_code == 200 else [f"loop {name}@{version['version']}: dry-run pin returned HTTP {pin.status_code}: {pin.text[:200]}"]


def _required_bindings(params: list | dict | None) -> dict:
    # A slot with a default resolves on its own; binding the literal "verify" to a
    # loop-reference slot would fail the ref grammar for the wrong reason.
    if not isinstance(params, list):
        return {}
    return {p["name"]: "verify" for p in params if isinstance(p, dict) and p.get("name") and p.get("default") is None}


def load_manifests(directory: Path) -> list[dict]:
    paths = sorted(directory.glob("*.json"))
    if not paths:
        raise SystemExit(f"no action manifests in {directory}")
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--actions-dir", type=Path, default=DEFAULT_ACTIONS_DIR)
    args = parser.parse_args(argv)
    headers = {"X-Api-Key": os.environ["CONTEXT_SERVICE_API_KEY"]} if os.environ.get("CONTEXT_SERVICE_API_KEY") else {}
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=30.0) as client:
        results = run_checks(client, load_manifests(args.actions_dir))
    for name, failures in results:
        print(f"{'FAIL' if failures else 'PASS'} {name}" + "".join(f"\n  - {f}" for f in failures))
    return 1 if any(failures for _, failures in results) else 0


if __name__ == "__main__":
    sys.exit(main())
