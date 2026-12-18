"""Boot-time seeding of declared actions and the starter kit, and the result kept for /health/library.

A seeder whose `conflict` only reaches a log line is a Black Box: the operator sees
"loop will not resolve" with no cause. The outcome is kept on app.state instead."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass

from .seed_actions import declared_versions, load_action_manifests, seed_declared_actions
from .starter_kit import KitSyncReport, load_kit_settings, sync_starter_kit


@dataclass
class LibraryStatus:
    status: str
    actions: dict[str, str]
    kit: KitSyncReport

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "actions": self.actions,
            # "ahead" is not degraded (the row is newer than the manifest), but an
            # operator must be able to see it without reading logs.
            "ahead": sorted(name for name, outcome in self.actions.items() if outcome == "ahead"),
            "conflicts": sorted(name for name, outcome in self.actions.items() if outcome == "conflict"),
            "kit": asdict(self.kit),
        }


async def boot_library(pool, env: Mapping[str, str], *, skill_repo, prompt_repo, agent_def_repo, loop_repo) -> LibraryStatus:
    manifests = load_action_manifests()
    actions = await seed_declared_actions(pool, manifests)
    # StarterKitMissing is deliberately not caught: a required kit that is absent stops the boot.
    kit = await sync_starter_kit(
        load_kit_settings(env), skill_repo=skill_repo, prompt_repo=prompt_repo,
        agent_def_repo=agent_def_repo, loop_repo=loop_repo, declared_actions=declared_versions(manifests),
    )
    return LibraryStatus(status=_overall_status(actions, kit), actions=actions, kit=kit)


async def boot_library_for_app(app) -> LibraryStatus:
    """Wire boot_library to the repositories the lifespan already built."""
    state = app.state
    return await boot_library(
        state.db_pool, os.environ, skill_repo=state.skill_repo, prompt_repo=state.prompt_repo,
        agent_def_repo=state.agent_definition_repo, loop_repo=state.loop_repo,
    )


def _overall_status(actions: Mapping[str, str], kit: KitSyncReport) -> str:
    if "conflict" in actions.values() or kit.status == "degraded":
        return "degraded"
    return "disabled" if kit.status == "disabled" else "ok"
