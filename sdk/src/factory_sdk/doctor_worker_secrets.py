"""Doctor checks for worker-owned secrets. Everything here is names: no value is ever read or printed.

`worker_secrets` compares what the registry says runs need against what each
worker reported holding. `secret_literals` finds provider rows that still carry
a credential in the registry, which the control plane must never store.
"""
from __future__ import annotations

import re
from collections.abc import Mapping

import httpx

from factory_sdk.doctor_llm_provider import bound_provider_ids
from factory_sdk.probe_result import ProbeResult, ProbeStatus
from factory_sdk.loop_agents import LoopUnreadable, pinned_agents
from factory_sdk.registry import Fetch, Reply

WORKER_SECRETS_PROBE = "worker_secrets"
SECRET_LITERALS_PROBE = "secret_literals"
DEFAULT_ORCHESTRATOR_URL = "http://localhost:5085"
_SECRET_SHAPED_KEY = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD)$")
_SECRET_REF_PREFIX = "secret://"
_KEYLESS_PLACEHOLDERS = frozenset({"local"})
_PLAIN_FLAGS = frozenset({"0", "1", "true", "false", "yes", "no", "on", "off"})


def orchestrator_fetch(env: Mapping[str, str]) -> Fetch:
    """GET helper for the orchestrator; None on a transport failure so probes can DEFER."""
    base = env.get("FACTORY_ORCHESTRATOR_URL", DEFAULT_ORCHESTRATOR_URL).rstrip("/")
    key = env.get("ORCHESTRATOR_API_KEY", "")
    headers = {"X-Api-Key": key} if key else {}

    def fetch(path: str, params: dict | None = None) -> Reply | None:
        try:
            resp = httpx.get(f"{base}{path}", params=params, headers=headers, timeout=3.0)
        except httpx.HTTPError:
            return None
        return Reply(resp.status_code, resp.json() if resp.status_code == 200 else resp.text)
    return fetch


def probe_worker_secrets(fetch_registry: Fetch, fetch_orchestrator: Fetch) -> ProbeResult:
    required = _read_list(fetch_registry, "/secret-requirements")
    if required is None:
        return _defer(WORKER_SECRETS_PROBE, "registry not reachable; worker secrets unchecked")
    if not required:
        return ProbeResult(WORKER_SECRETS_PROBE, ProbeStatus.PASS, "no secrets are required by any definition", "")
    workers = _read_list(fetch_orchestrator, "/api/workers/readiness")
    if workers is None:
        return _defer(WORKER_SECRETS_PROBE, "orchestrator not reachable; worker secrets unchecked")
    in_use, optional = _split_by_use(required, fetch_registry)
    result = _compare(sorted(in_use), workers)
    return _with_optional_warning(result, workers, optional)


def _split_by_use(required: list[dict], fetch_registry: Fetch) -> tuple[list[str], dict[str, list[str]]]:
    """Names a run in use needs, and the rest keyed by the loop that declared them.

    In use: an agent-bound provider, the platform default loop and the agents it pins.
    Project-default and trigger loops are not read here, so a secret only they need
    surfaces as a WARN naming the loop, never a FAIL."""
    used = _used_declarers(fetch_registry)
    in_use: list[str] = []
    optional: dict[str, list[str]] = {}
    for item in required:
        owners = [(d.get("kind"), d.get("id")) for d in item.get("declared_by") or []]
        if not owners or any(owner in used for owner in owners):
            in_use.append(item["name"])
        else:
            optional[item["name"]] = sorted({f"{kind} {owner}" for kind, owner in owners})
    return in_use, optional


def _used_declarers(fetch_registry: Fetch) -> set[tuple[str, str]]:
    used = {("provider", pid) for pid in bound_provider_ids(fetch_registry)}
    reply = fetch_registry("/api/platform-settings/default-loop-template")
    loop_name = (reply.body or {}).get("name") if reply and reply.status == 200 and isinstance(reply.body, dict) else None
    if loop_name:
        used.add(("loop", loop_name))
        used |= {("agent", name) for name, _ in _pinned_or_none(fetch_registry, loop_name)}
    return used


def _pinned_or_none(fetch_registry: Fetch, loop_name: str) -> list[tuple[str, int]]:
    try:
        return pinned_agents(fetch_registry, loop_name)
    except LoopUnreadable:
        return []


def _with_optional_warning(result: ProbeResult, workers: list[dict], optional: dict[str, list[str]]) -> ProbeResult:
    missing = {n: o for n, o in optional.items() if any(n not in (w.get("secretNames") or []) for w in workers)}
    if result.status is not ProbeStatus.PASS or not missing:
        return result
    parts = [f"{name} (needed only if you run {' or '.join(owners)})" for name, owners in sorted(missing.items())]
    return ProbeResult(WORKER_SECRETS_PROBE, ProbeStatus.WARN, "unused definitions need: " + "; ".join(parts),
                       "Add NAME=<value> to the worker secrets file (FACTORY_SECRETS_FILE) before running them.")


def _compare(needed: list[str], workers: list[dict]) -> ProbeResult:
    if not workers:
        return ProbeResult(WORKER_SECRETS_PROBE, ProbeStatus.FAIL,
                           f"no worker has reported readiness; runs need {', '.join(needed)}",
                           "Start a worker (it reports its secret names on boot), then re-run `factory doctor`.")
    problems = [problem for worker in workers if (problem := _worker_problem(worker, needed))]
    if problems:
        return ProbeResult(WORKER_SECRETS_PROBE, ProbeStatus.FAIL, "; ".join(problems),
                           "Add NAME=<value> lines to the worker secrets file (FACTORY_SECRETS_FILE), "
                           "then restart that worker.")
    return ProbeResult(WORKER_SECRETS_PROBE, ProbeStatus.PASS,
                       f"{len(workers)} worker(s) hold all {len(needed)} required secret name(s)", "")


def _worker_problem(worker: dict, needed: list[str]) -> str:
    worker_id = worker.get("workerId", "?")
    if worker.get("stale"):
        return f"worker {worker_id} readiness is stale (not trusted)"
    held = set(worker.get("secretNames") or [])
    missing = [name for name in needed if name not in held]
    return f"worker {worker_id} is missing {', '.join(missing)}" if missing else ""


def probe_secret_literals(fetch_registry: Fetch) -> ProbeResult:
    providers = _read_list(fetch_registry, "/providers")
    if providers is None:
        return _defer(SECRET_LITERALS_PROBE, "registry not reachable; provider secrets unchecked")
    offenders = [item for provider in providers for item in _provider_offenders(provider)]
    if offenders:
        return ProbeResult(SECRET_LITERALS_PROBE, ProbeStatus.FAIL,
                           f"providers hold a credential the registry must not store: {', '.join(offenders)}",
                           "Run `factory provider set-secret <provider> <ENV_KEY> <name>` and put the value "
                           "in the worker secrets file.")
    return ProbeResult(SECRET_LITERALS_PROBE, ProbeStatus.PASS, "no provider stores a credential literal", "")


def _provider_offenders(provider: dict) -> list[str]:
    declared = {ref.get("env_key") for ref in provider.get("secret_refs") or []}
    return [f"{provider.get('id', '?')}/{key}" for key, value in (provider.get("env_vars") or {}).items()
            if _is_literal_credential(key, value) or _is_undeclared_ref(key, value, declared)]


def _is_literal_credential(key: str, value: object) -> bool:
    return (bool(_SECRET_SHAPED_KEY.search(key)) and isinstance(value, str)
            and bool(value) and not value.startswith(_SECRET_REF_PREFIX)
            and value not in _KEYLESS_PLACEHOLDERS and value.lower() not in _PLAIN_FLAGS)


def _is_undeclared_ref(key: str, value: object, declared: set) -> bool:
    return isinstance(value, str) and value.startswith(_SECRET_REF_PREFIX) and key not in declared


def _read_list(fetch: Fetch, path: str) -> list[dict] | None:
    reply = fetch(path)
    if reply is None or reply.status != 200 or not isinstance(reply.body, list):
        return None
    return reply.body


def _defer(name: str, detail: str) -> ProbeResult:
    return ProbeResult(name, ProbeStatus.DEFER, detail, "")
