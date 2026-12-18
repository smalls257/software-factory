"""Which saved state a resumed run may take back."""
from __future__ import annotations

from typing import Any

from factory.state import FactoryState

# The container and workspace belong to the sandbox this worker just provisioned; a saved id would
# point the resumed run at a sandbox that no longer exists.
_PER_SANDBOX_FIELDS = ("container_id", "workspace")


def restorable_state_fields(saved: dict[str, Any]) -> dict[str, Any]:
    known = {k: v for k, v in saved.items() if k in FactoryState.model_fields}
    return {k: v for k, v in known.items() if k not in _PER_SANDBOX_FIELDS}
