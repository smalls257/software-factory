import type { CommandPaletteItem } from '../../core/shellTypes';
import { describeAttention } from '../../core/attentionLabel';
import { cleanTaskTitle } from '../../core/sessionRowModel';
import { CALM_WORKSPACE_METAS } from '../../core/studioTypes';
import type { FactoryState } from '../../state/storeTypes';

/** "shell" is an implementation word; to a reader these entries are pages of the app. */
const KIND_LABELS: Readonly<Record<string, string>> = { shell: 'Page' };

export function paletteKindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind;
}

type Run = FactoryState['runs'][number];

/** Title is the task title, as in the Sessions list; the run id only tells same-titled runs apart. */
export function runPaletteItem(r: Run): CommandPaletteItem {
  const title = cleanTaskTitle(r.task?.title) || `Session ${r.id.slice(0, 8)}`;
  const repo = r.task?.repo ? ` · ${r.task.repo}` : '';
  return {
    id: `run:${r.id}`, kind: 'run', title, subtitle: `${r.status} · run ${r.id.slice(0, 8)}${repo}`,
    shellTarget: 'sessions', selectionPatch: { runId: r.id, entityKind: 'run', entityId: r.id },
  };
}

function pageItems(): CommandPaletteItem[] {
  return CALM_WORKSPACE_METAS.map((ws) => ({
    id: `shell:${ws.id}`, kind: 'shell', title: ws.label, subtitle: `${ws.path} · ${ws.description}`, shellTarget: ws.id,
  }));
}

function projectItems(state: FactoryState): CommandPaletteItem[] {
  return state.projects.map((p) => ({
    id: `proj:${p.id}`, kind: 'project', title: p.name, subtitle: `Project · ${p.defaultLoopRef ?? p.status}`,
    shellTarget: 'intake', selectionPatch: { projectId: p.id, entityKind: 'project', entityId: p.id },
  }));
}

function definitionItems(state: FactoryState): CommandPaletteItem[] {
  const loops = state.loops.map((l): CommandPaletteItem => ({
    id: `loop:${l.name}`, kind: 'loop', title: l.name, subtitle: `Loop · ${l.namespace}`, shellTarget: 'studio',
    selectionPatch: { loopName: l.name, loopVersion: null, entityKind: 'loop', entityId: l.name },
  }));
  const agents = state.agentDefinitions.map((a): CommandPaletteItem => ({
    id: `agent:${a.name}`, kind: 'agent', title: `${a.name}@${a.version}`, subtitle: a.description || 'Org Agent Definition',
    shellTarget: 'studio', selectionPatch: { entityKind: 'agent', entityId: a.name },
  }));
  return [...loops, ...agents];
}

function operationalItems(state: FactoryState): CommandPaletteItem[] {
  const triggers = state.triggers.map((t): CommandPaletteItem => ({
    id: `trig:${t.trigger.id}`, kind: 'trigger', title: t.trigger.name, subtitle: `Trigger · ${t.trigger.loop_ref}`,
    shellTarget: 'intake', selectionPatch: { entityKind: 'trigger', entityId: t.trigger.id },
  }));
  const attention = state.attention.map((a): CommandPaletteItem => ({
    id: `att:${a.id}`, kind: 'attention', title: describeAttention(a.eventType, a.node), subtitle: a.message,
    shellTarget: 'sessions', selectionPatch: { runId: a.runId, entityKind: 'attention', entityId: a.id },
  }));
  const providers = state.providers.map((p): CommandPaletteItem => ({
    id: `prov:${p.id}`, kind: 'provider', title: p.display_name, subtitle: `Provider · ${p.id}`,
    shellTarget: 'settings', selectionPatch: { entityKind: 'provider', entityId: p.id },
  }));
  return [...triggers, ...attention, ...providers];
}

export function buildPaletteItems(state: FactoryState): CommandPaletteItem[] {
  return [...pageItems(), ...projectItems(state), ...state.runs.map(runPaletteItem), ...definitionItems(state), ...operationalItems(state)];
}

export function matchesPaletteQuery(item: CommandPaletteItem, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return [item.title, item.subtitle, item.kind, paletteKindLabel(item.kind)].some((field) => field.toLowerCase().includes(q));
}
