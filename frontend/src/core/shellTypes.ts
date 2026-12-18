import type { CalmWorkspaceId } from './studioTypes';

export type ShellId = CalmWorkspaceId;

export type EntityKind =
  | 'project'
  | 'run'
  | 'loop'
  | 'agent'
  | 'trigger'
  | 'provider'
  | 'attention';

export interface SelectionState {
  projectId: string | null;
  runId: string | null;
  loopName: string | null;
  loopVersion: number | null;
  entityKind: EntityKind | null;
  entityId: string | null;
}

export interface CommandPaletteItem {
  id: string;
  kind: EntityKind | 'shell';
  title: string;
  subtitle: string;
  shellTarget?: ShellId;
  selectionPatch?: Partial<SelectionState>;
}
