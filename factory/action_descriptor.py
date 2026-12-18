"""One declaration per action: name, version, title and description stated once.

The declared version replaces whatever number one database happened to count
to, so a loop that pins `open_pull_request@2` resolves the same on every install. The
manifest is the form context-service can read, because its image cannot
import `factory/`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any

_UNHASHED_KEYS = frozenset({"content_hash", "history"})


@dataclass(frozen=True)
class ActionDescriptor:
    name: str
    version: int
    title: str
    description: str  # what it does. "Use when ...". "Do not use ...".
    node_type: str  # "action" | "gate" | "evaluator"
    entry: str  # attribute path in the module, e.g. "check_python_node" or "NODE_IMPL.run"
    reads: tuple[str, ...] = ()
    writes: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    gate_policy: str | None = None  # "fail_closed" | "fail_open" | "route_to_human" | None
    required_secrets: tuple[dict, ...] = ()
    operation_summary: str = ""

    def __post_init__(self) -> None:
        if self.version < 1:
            raise ValueError(f"{self.name!r}: version must be >= 1, got {self.version}")
        if not self.name:
            raise ValueError("action name must not be empty")
        if not self.title:
            raise ValueError(f"{self.name!r}: title must not be empty")
        if not self.entry:
            raise ValueError(f"{self.name!r}: entry must not be empty")


def describe_catalog_action(
    catalog_node: Any, *, version: int, title: str, reads: tuple[str, ...] = (), tags: tuple[str, ...] = (),
    secrets: Iterable[Any] = (),
) -> ActionDescriptor:
    """Copies name, description and writes from CATALOG_NODE so those facts stay stated once.

    Pass the module's REQUIRED_SECRETS as `secrets`; the generator rejects a module that omits them.
    """
    return ActionDescriptor(
        name=catalog_node.name,
        version=version,
        title=title,
        description=catalog_node.description,
        node_type="action",
        entry="NODE_IMPL.run",
        reads=tuple(reads),
        writes=tuple(catalog_node.declared_writes),
        tags=tuple(tags),
        required_secrets=secret_requirements(secrets),
    )


def secret_requirements(secrets: Iterable[Any]) -> tuple[dict, ...]:
    """The persisted fields of each SecretReq. Its description is documentation on the factory side only."""
    return tuple({"name": s.name, "scope_kind": s.scope_kind, "required": s.required} for s in secrets)


def function_ref_for(module_name: str, descriptor: ActionDescriptor) -> str:
    return f"{module_name}.{descriptor.entry}"


def manifest_for(module_name: str, descriptor: ActionDescriptor) -> dict:
    """Manifest without `history`; the generator merges history from the file on disk."""
    fields = asdict(descriptor)
    del fields["entry"]
    for key in ("reads", "writes", "tags", "required_secrets"):
        fields[key] = list(fields[key])
    manifest = {**fields, "function_ref": function_ref_for(module_name, descriptor)}
    manifest["content_hash"] = content_hash(manifest)
    return manifest


def content_hash(manifest: dict) -> str:
    hashed = {k: v for k, v in manifest.items() if k not in _UNHASHED_KEYS}
    canonical = json.dumps(hashed, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
