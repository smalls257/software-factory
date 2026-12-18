"""A keyed digest that exists only for the length of one export run.

Violation prevented: the control plane holding something derived from a secret value. The ledger that
lets migration 060 rewrite only values the operator already exported used a plain SHA-256 of each
value, which an attacker with the database can guess offline for any low-entropy password. The key
here is random, lives in this process and in one transaction-local setting, and is never written
anywhere, so the digests left behind in the ledger match nothing and can be guessed against nothing.
"""
from __future__ import annotations

import hashlib
import secrets

SETTING = "factory.export_key"


class ExportDigest:
    def __init__(self, key: str | None = None) -> None:
        self._key = key or secrets.token_hex(32)

    def of(self, value: str) -> str:
        return hashlib.sha256(f"{self._key}:{value}".encode("utf-8")).hexdigest()

    async def install(self, conn) -> None:
        """Make the key visible to migration 060 for the current transaction only."""
        await conn.execute("SELECT set_config($1, $2, true)", SETTING, self._key)
