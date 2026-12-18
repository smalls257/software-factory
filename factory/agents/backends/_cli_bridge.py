"""Client for the host CLI bridge: refuses to call it without a per-install token (F-10)."""

from __future__ import annotations

from typing import Any

import httpx

from factory.agents.backends._cli_stream import CliRunResult, CliStreamAccumulator

RETIRED_DEFAULT_TOKEN = "local-dev-bridge"


def invoke_local_bridge(bridge_url: str, token: str, payload: dict[str, Any], callback, timeout_s: int) -> CliRunResult:
    acc = CliStreamAccumulator()
    if not token or token == RETIRED_DEFAULT_TOKEN:
        # The bridge runs a bypass-permissions CLI on the host; a guessable default would let anything reach it.
        return acc.finalize(returncode=1, stderr_lines=["HOST_CLI_BRIDGE_TOKEN is unset or the retired default; run `factory init`\n"])
    try:
        with httpx.stream("POST", f"{bridge_url.rstrip('/')}/run", json=payload, headers={"X-Bridge-Token": token}, timeout=float(timeout_s)) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if line:
                    acc.feed_line(line + "\n", callback)
    except httpx.HTTPError as exc:
        return acc.finalize(returncode=1, stderr_lines=[f"HOST_CLI_BRIDGE_URL failed: {exc}\n"])
    return acc.finalize(returncode=0, stderr_lines=[])
