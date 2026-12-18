"""The CLI engine's run result: `PIResult` plus what only the CLI reports."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from factory.agents.backends.pi import PIResult


@dataclass
class CliRunResult(PIResult):
    """`PIResult` extension carrying `raw_output` for `AgentResult` parity."""

    raw_output: str = ""
    # None means the CLI reported no cost; 0.0 would claim a free run.
    total_cost_usd: float | None = None
    # role_runner picks the classifier's engine vocabulary from the result, not from the dispatcher.
    engine: str = "cli"


# Cache reads re-bill the same context every turn; counting them makes a long session look
# like it consumed many times its real work, so they are priced via total_cost_usd instead.
_TOKEN_KEYS = ("input_tokens", "cache_creation_input_tokens", "output_tokens")


def usage_tokens(usage: Any) -> int:
    """Tokens one message or result reports, without re-counted cache reads."""
    if not isinstance(usage, dict):
        return 0
    if total := usage.get("total_tokens") or usage.get("totalTokens"):
        return int(total)
    return sum(int(usage.get(k) or 0) for k in _TOKEN_KEYS)
