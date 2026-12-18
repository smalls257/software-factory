import type { Project } from '../../../core/executionTypes';
import type { Loop } from '../../../core/catalogTypes';
import { followsNewest, newestRefsOnly, upgradeToNewest } from '../../../core/newestRefs';

type LoopSummary = Pick<Loop, 'name' | 'is_active' | 'latest_version'>;

// A project default that follows the newest version shows as today's exact ref; a pinned default is
// kept as chosen. With no project default, the Studio selection's newest version is used.
export function defaultLoopForProject(project: Project | null, selectedLoopName: string | null, loops: ReadonlyArray<LoopSummary>): string {
  const published = publishedLoopRefs(loops);
  const projectDefault = project?.defaultLoopRef;
  if (projectDefault) return followsNewest(projectDefault) ? upgradeToNewest(projectDefault, published) : projectDefault;
  const selected = selectedLoopName ? published.find((ref) => ref.startsWith(`${selectedLoopName}@`)) : undefined;
  return selected ?? published[0] ?? '';
}

export function defaultParamsJsonForProject(project: Project | null): string {
  const slots = project?.slotOverrides;
  return slots && Object.keys(slots).length > 0 ? JSON.stringify(slots, null, 2) : '{}';
}

export function resolveTargetProject(projects: Project[], presetProject: string | undefined, selectedId: string | null): Project | null {
  const fromPreset = presetProject ? projects.find((p) => p.id === presetProject || p.name === presetProject) ?? null : null;
  return fromPreset ?? projects.find((p) => p.id === selectedId) ?? projects[0] ?? null;
}

// Offer each active loop at its newest published version; a loop with nothing published cannot run.
export function buildLoopOptions(loops: ReadonlyArray<LoopSummary>, defaultLoopRef?: string | null): string[] {
  const published = publishedLoopRefs(loops).sort();
  return newestRefsOnly([...(defaultLoopRef ? [upgradeToNewest(defaultLoopRef, published)] : []), ...published]);
}

function publishedLoopRefs(loops: ReadonlyArray<LoopSummary>): string[] {
  return loops.filter((l) => l.is_active && l.latest_version).map((l) => `${l.name}@${l.latest_version}`);
}
