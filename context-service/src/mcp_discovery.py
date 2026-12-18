from __future__ import annotations

from dataclasses import dataclass

from .models import ToolDef


@dataclass
class ReconcileResult:
    created: list[ToolDef]
    updated: list[ToolDef]
    removed: list[ToolDef]

    def __getitem__(self, key: str):
        return getattr(self, key)


def reconcile_tools(
    existing: list[ToolDef],
    discovered: list[dict],
    server_id: str,
) -> ReconcileResult:
    existing_by_name = {t.name: t for t in existing}
    discovered_names = {d["name"] for d in discovered}

    created: list[ToolDef] = []
    updated: list[ToolDef] = []
    removed: list[ToolDef] = []

    for disc in discovered:
        name = disc["name"]
        input_schema = disc.get("inputSchema")
        desc = disc.get("description", "")

        if name in existing_by_name:
            tool = existing_by_name[name]
            # A server that lists the tool again has brought it back; leaving it
            # inactive would make rediscovery succeed while the tool stays unusable.
            updated.append(tool.model_copy(update={
                "input_schema": input_schema,
                "is_active": True,
            }))
        else:
            created.append(ToolDef(
                name=name,
                server_id=server_id,
                description=desc,
                input_schema=input_schema,
            ))

    for name, tool in existing_by_name.items():
        if name not in discovered_names and tool.is_active:
            removed.append(tool.model_copy(update={"is_active": False}))

    return ReconcileResult(created=created, updated=updated, removed=removed)
