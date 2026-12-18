from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

from factory.state import FactoryState

ScopeKind = Literal["global", "project", "env", "lifecycle"]


@dataclass(frozen=True)
class SecretReq:
    """Catalog-node-declared secret requirement.

    `scope_kind` matches the context-service Pydantic SecretReq enum so the
    seed payload maps directly to the DB row. `description` is factory-side
    only (not persisted) — used in CLI/docs output. `required=False` lets a
    node declare a secret it can run without (e.g. registry creds for
    insecure-registry local dev); the runner returns `None` in plaintext for
    missing optionals instead of failing execution.
    """
    name: str
    scope_kind: ScopeKind = "env"
    description: str | None = None
    required: bool = True

    def __post_init__(self) -> None:
        if self.scope_kind not in ("global", "project", "env", "lifecycle"):
            raise ValueError(f"invalid scope_kind {self.scope_kind!r}")


@dataclass(frozen=True)
class CatalogNode:
    """Static descriptor seeded into context-service.catalog_nodes.

    `frozen=True` blocks field reassignment but does not deep-freeze the
    contained collections — callers must treat the descriptor as read-only
    after the module-level CATALOG_NODE singleton is constructed.
    """
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    declared_writes: list[str] = field(default_factory=list)
    timeout_seconds: int = 300


class CatalogNodeImpl(ABC):
    """Runtime contract for a catalog node.

    Paired with a CatalogNode descriptor in the same module via the
    NODE_IMPL module-level attribute (singleton instance).
    """

    @abstractmethod
    async def run(self, state: FactoryState) -> FactoryState: ...
