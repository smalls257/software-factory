"""Publish a starter-kit folder to the registries.

Guards against the silent empty library: Docker creates an empty folder for a
missing mount, and parsing it yields zero items with no error. A kit that is
present but partly bad degrades the report instead of stopping the boot."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ..core.loop_payload import normalize_loop_payload
from ..git_sync_parsers import ParsedArtifacts, parse_repository
from .agent_publish import KitItemConflict, publish_agent
from .integrity import kit_content_hash, lock_problem_index, name_mismatch_problems
from .loop_order import child_loop_names, order_loops_by_dependency
from .manifest import missing_required_actions, read_kit_manifest
from .named_publish import publish_named_item
from .settings import KitSettings

logger = logging.getLogger(__name__)


@dataclass
class KitSyncReport:
    status: str
    kit_name: str = ""
    kit_version: str = ""
    content_hash: str = ""
    counts: dict[str, int] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


async def sync_starter_kit(settings: KitSettings, *, skill_repo, prompt_repo, agent_def_repo, loop_repo,
                           declared_actions: dict[str, int]) -> KitSyncReport:
    if settings.mode == "disabled":
        return KitSyncReport(status="disabled")
    manifest = read_kit_manifest(settings.directory)
    action_problems = missing_required_actions(manifest, declared_actions)
    report = _opening_report(settings, manifest, action_problems)
    if (parsed := _parse_or_report(settings, manifest, report)) is not None:
        blocked = _blocked_items(settings, parsed, report)
        await _publish_leaf_kinds(report, parsed, {"skill": skill_repo, "prompt": prompt_repo, "agent": agent_def_repo}, blocked)
        # A loop calling an action the platform lacks would fail at run time, not at publish time.
        await _publish_loops(report, parsed.loops, None if action_problems else loop_repo, blocked, manifest)
    report.status = "degraded" if report.problems else "ok"
    return report


def _opening_report(settings: KitSettings, manifest: dict, action_problems: list[str]) -> KitSyncReport:
    report = KitSyncReport(status="ok", kit_name=manifest["name"], kit_version=manifest["version"],
                           content_hash=kit_content_hash(settings.directory), problems=list(action_problems))
    report.counts["loops"] = 0
    return report


def _parse_or_report(settings: KitSettings, manifest: dict, report: KitSyncReport) -> ParsedArtifacts | None:
    try:
        return parse_repository(settings.directory, "", manifest.get("namespace", "local"))
    except ValueError as exc:
        report.problems.append(f"kit files could not be parsed, nothing published: {exc}")
        logger.error("starter kit parse failed: %s", exc)
        return None


def _blocked_items(settings: KitSettings, parsed: ParsedArtifacts, report: KitSyncReport) -> set[tuple[str, str]]:
    problems = lock_problem_index(settings.directory)
    for kind, items in _items_by_kind(parsed).items():
        problems.update(name_mismatch_problems(kind, items))
    report.problems.extend(problems.values())
    return set(problems)


def _items_by_kind(parsed: ParsedArtifacts) -> dict[str, list]:
    return {"skill": parsed.skills, "prompt": parsed.prompts, "agent": parsed.agents, "loop": parsed.loops}


async def _publish_leaf_kinds(report: KitSyncReport, parsed: ParsedArtifacts, repos: dict, blocked: set) -> None:
    publishers = {"skill": lambda item: publish_named_item(repos["skill"], item),
                  "prompt": lambda item: publish_named_item(repos["prompt"], item),
                  "agent": lambda item: publish_agent(repos["agent"], item)}
    for kind, publish in publishers.items():
        items = _items_by_kind(parsed)[kind]
        report.counts[kind + "s"] = await _publish_each(report, kind, items, publish, blocked)


async def _publish_each(report: KitSyncReport, kind: str, items: list, publish, blocked: set) -> int:
    """One bad item becomes a reported problem; the rest still publish."""
    ok = [await _publish_one(report, kind, item, publish) for item in items if (kind, item.name) not in blocked]
    return sum(ok)


async def _publish_one(report: KitSyncReport, kind: str, item, publish) -> bool:
    try:
        await publish(item)
        return True
    except KitItemConflict as exc:
        report.problems.append(str(exc))
        logger.error("starter kit conflict: %s", exc)
    except Exception as exc:  # reported in the sync report and logged, never swallowed
        report.problems.append(f"{kind} {item.name}: {exc}")
        logger.error("starter kit %s %s failed to publish: %s", kind, item.name, exc, exc_info=True)
    return False


async def _publish_loops(report: KitSyncReport, loops: list, loop_repo, blocked: set, manifest: dict) -> None:
    if loop_repo is None:
        return
    try:
        ordered = order_loops_by_dependency(loops)
    except ValueError as exc:
        report.problems.append(f"loops not published: {exc}")
        logger.error("starter kit loop order invalid: %s", exc)
        return
    publish = _loop_publisher(loop_repo, manifest.get("namespace", "local"))
    report.counts["loops"] = await _publish_in_order(report, ordered, publish, blocked)


async def _publish_in_order(report: KitSyncReport, ordered: list, publish, blocked: set) -> int:
    """Children come first, so a failed child is known before its parents are tried."""
    unpublished = {name for kind, name in blocked if kind == "loop"}
    published = 0
    for loop in ordered:
        if loop.name in unpublished:
            continue
        broken = sorted(child_loop_names(loop) & unpublished)
        if broken:
            report.problems.append(f"loop {loop.name} not published: child loop {', '.join(broken)} was not published")
        if broken or not await _publish_one(report, "loop", loop, publish):
            unpublished.add(loop.name)
        else:
            published += 1
    return published


def _loop_publisher(loop_repo, namespace: str):
    async def publish(loop) -> None:
        definition = {**loop.definition, "namespace": loop.definition.get("namespace", namespace), "name": loop.name}
        await loop_repo.publish_loop_version(normalize_loop_payload(definition))
    return publish
