import type { EntityKind, SelectionState, ShellId } from './shellTypes';
import { CALM_WORKSPACE_METAS } from './studioTypes';

export interface ParsedRoute {
  shellId: ShellId;
  selection: SelectionState;
}

const VALID_ENTITY_KINDS = new Set<EntityKind>([
  'project', 'run', 'loop', 'agent', 'trigger', 'provider', 'attention',
]);

export function createEmptySelection(): SelectionState {
  return {
    projectId: null,
    runId: null,
    loopName: null,
    loopVersion: null,
    entityKind: null,
    entityId: null,
  };
}

export function shellFromPathname(pathname: string): ShellId {
  const normalized = pathname.replace(/\/+$/, '') || '/sessions';
  const match = CALM_WORKSPACE_METAS.find(
    (s) => normalized === s.path || normalized.startsWith(`${s.path}/`),
  );
  return match ? match.id : 'sessions';
}

export function pathForShell(shellId: ShellId): string {
  const found = CALM_WORKSPACE_METAS.find((s) => s.id === shellId);
  return found ? found.path : '/sessions';
}

function parseLoopParam(raw: string | null): { loopName: string | null; loopVersion: number | null } {
  if (!raw) return { loopName: null, loopVersion: null };
  const atIndex = raw.lastIndexOf('@');
  if (atIndex <= 0) return { loopName: raw, loopVersion: null };
  const name = raw.slice(0, atIndex);
  const verNum = Number.parseInt(raw.slice(atIndex + 1), 10);
  return {
    loopName: name,
    loopVersion: Number.isFinite(verNum) && verNum > 0 ? verNum : null,
  };
}

function parseEntityParam(raw: string | null): { entityKind: EntityKind | null; entityId: string | null } {
  if (!raw) return { entityKind: null, entityId: null };
  const colonIdx = raw.indexOf(':');
  if (colonIdx <= 0) return { entityKind: null, entityId: raw };
  const kindCandidate = raw.slice(0, colonIdx) as EntityKind;
  const id = raw.slice(colonIdx + 1) || null;
  return {
    entityKind: VALID_ENTITY_KINDS.has(kindCandidate) ? kindCandidate : null,
    entityId: id,
  };
}

export function parseShellRoute(pathname: string, search: string): ParsedRoute {
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
  const shellId = shellFromPathname(pathname);
  const { loopName, loopVersion } = parseLoopParam(params.get('loop'));
  const { entityKind, entityId } = parseEntityParam(params.get('entity'));

  return {
    shellId,
    selection: {
      projectId: params.get('project') || null,
      runId: params.get('run') || null,
      loopName,
      loopVersion,
      entityKind,
      entityId,
    },
  };
}

export function buildShellUrl(shellId: ShellId, selection: SelectionState): string {
  const basePath = pathForShell(shellId);
  const params = new URLSearchParams();
  if (selection.projectId) params.set('project', selection.projectId);
  if (selection.runId) params.set('run', selection.runId);
  if (selection.loopName) {
    const loopValue = selection.loopVersion !== null
      ? `${selection.loopName}@${selection.loopVersion}`
      : selection.loopName;
    params.set('loop', loopValue);
  }
  if (selection.entityKind && selection.entityId) {
    params.set('entity', `${selection.entityKind}:${selection.entityId}`);
  } else if (selection.entityId) {
    params.set('entity', selection.entityId);
  }

  const query = params.toString();
  return query ? `${basePath}?${query}` : basePath;
}
