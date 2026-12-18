"""Which worker env keys are credentials an agent process must never inherit.

Violation prevented: Infected Core. The worker's own identity (GitHub tokens, App keys, orchestrator
and tracing secrets) must not leak into node env, where it would override the run's repo-narrowed token.
"""
from __future__ import annotations

import re

_CREDENTIAL_KEY = re.compile(r"(^|_)(key|token|secret|password|credentials?)$|private_key|^factory_secret_")
_PUBLIC_KEY = re.compile(r"(^|_)public_key$")


def is_worker_credential_key(name: str) -> bool:
    lowered = name.lower()
    return bool(_CREDENTIAL_KEY.search(lowered)) and not _PUBLIC_KEY.search(lowered)
