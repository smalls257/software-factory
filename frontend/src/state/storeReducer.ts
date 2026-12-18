import type { HubKey } from '../api/realtimeClient';
import type { TriggerFiring } from '../core/executionTypes';
import { createInitialHarnessSurfaceState, normalizeWireRunStatus, type HarnessSurfaceState } from '../core/harnessTypes';
import type { ApiErrorPayload, HubConnectionStatus, SandboxMode } from '../core/platformTypes';
import { createInitialHubSurfaceState, type HubSurfaceState } from '../core/registrySourceTypes';
import type { SelectionState, ShellId } from '../core/shellTypes';
import { createEmptySelection } from '../core/urlRouting';
import { createInitialStudioSurfaceState, type StudioSurfaceState } from './storeStudioActions';
import type { FactoryState, ResourceKey, ToastMessage } from './storeTypes';

export type HarnessPatch = Partial<HarnessSurfaceState> | ((prev: HarnessSurfaceState) => Partial<HarnessSurfaceState>);

export type StoreAction =
  | { type: 'SET_SHELL'; shellId: ShellId }
  | { type: 'SET_SELECTION'; patch: Partial<SelectionState> }
  | { type: 'SET_ROUTE'; shellId: ShellId; selection: SelectionState }
  | { type: 'SET_LOADING'; resource: ResourceKey; loading: boolean }
  | { type: 'SET_ERROR'; resource: ResourceKey; error: ApiErrorPayload | null }
  | { type: 'MERGE_STATE'; patch: Partial<FactoryState> }
  | { type: 'APPEND_OUTPUT'; runId: string; stream: string; chunk: string; node: string }
  | { type: 'APPLY_RUN_STATUS'; runId: string; status?: string; prUrl?: string; error?: string }
  | { type: 'SET_TRIGGER_FIRINGS'; triggerId: string; firings: TriggerFiring[] }
  | { type: 'REMOVE_TRIGGER'; id: string }
  | { type: 'SET_HUB_STATUS'; hub: HubKey; status: HubConnectionStatus; error?: string }
  | { type: 'SET_SANDBOX_MODE'; mode: SandboxMode }
  | { type: 'SET_PALETTE_OPEN'; open: boolean }
  | { type: 'SET_GOAL_MODAL_OPEN'; open: boolean }
  | { type: 'MERGE_HUB_SURFACE'; patch: Partial<HubSurfaceState> }
  | { type: 'MERGE_STUDIO_SURFACE'; patch: Partial<StudioSurfaceState> }
  | { type: 'MERGE_HARNESS_SURFACE'; patch: HarnessPatch }
  | { type: 'ADD_TOAST'; toast: ToastMessage }
  | { type: 'DISMISS_TOAST'; id: string };

export function createInitialFactoryState(
  initialShell: ShellId = 'sessions',
  initialSelection: SelectionState = createEmptySelection(),
): FactoryState {
  return {
    activeShell: initialShell,
    selection: initialSelection,
    projects: [],
    runs: [],
    tasks: [],
    selectedRun: null,
    selectedRunSteps: [],
    selectedRunCycles: [],
    selectedRunTree: null,
    selectedRunPrSummary: null,
    selectedRunOutput: [],
    selectedRunOutputTotal: null,
    triggers: [],
    triggerFirings: {},
    attention: [],
    loops: [],
    selectedLoopVersion: null,
    selectedPin: null,
    agentDefinitions: [],
    agentProfiles: [],
    catalogNodes: [],
    mcpServers: [],
    tools: [],
    stateFields: [],
    providers: [],
    agentContainers: [],
    containerSettings: null,
    sandboxMode: 'Docker',
    defaultLoopTemplate: null,
    orchestratorHealth: null,
    contextHealth: null,
    hubTelemetry: { runs: 'disconnected', projects: 'disconnected' },
    loading: {},
    errors: {},
    toasts: [],
    commandPaletteOpen: false,
    goalModalOpen: false,
    hubSurface: createInitialHubSurfaceState(),
    studioSurface: createInitialStudioSurfaceState(),
    harness: createInitialHarnessSurfaceState(),
  };
}

function setResourceError(state: FactoryState, resource: ResourceKey, error: ApiErrorPayload | null): FactoryState {
  const nextErrors = { ...state.errors };
  if (error) nextErrors[resource] = error;
  else delete nextErrors[resource];
  return { ...state, errors: nextErrors };
}

function appendRunOutput(
  state: FactoryState,
  action: Extract<StoreAction, { type: 'APPEND_OUTPUT' }>,
): FactoryState {
  if (state.selection.runId !== action.runId) return state;
  const chunk = { seq: state.selectedRunOutput.length + 1, stream: action.stream, content: action.chunk, node: action.node };
  return { ...state, selectedRunOutput: [...state.selectedRunOutput.slice(-19999), chunk] };
}

function applyRunStatus(
  state: FactoryState,
  action: Extract<StoreAction, { type: 'APPLY_RUN_STATUS' }>,
): FactoryState {
  const normalized = action.status ? normalizeWireRunStatus(action.status) : null;
  const runs = state.runs.map((r) =>
    r.id === action.runId
      ? { ...r, status: normalized ?? r.status, prUrl: action.prUrl ?? r.prUrl, error: action.error ?? r.error }
      : r,
  );
  const selectedRun = state.selectedRun?.id === action.runId
    ? {
        ...state.selectedRun,
        status: normalized ?? state.selectedRun.status,
        prUrl: action.prUrl ?? state.selectedRun.prUrl,
        error: action.error ?? state.selectedRun.error,
      }
    : state.selectedRun;
  return { ...state, runs, selectedRun };
}

type HandlerMap = { [K in StoreAction['type']]: (s: FactoryState, a: Extract<StoreAction, { type: K }>) => FactoryState };

const HANDLERS: HandlerMap = {
  SET_SHELL: (s, a) => ({ ...s, activeShell: a.shellId }),
  SET_SELECTION: (s, a) => ({ ...s, selection: { ...s.selection, ...a.patch } }),
  SET_ROUTE: (s, a) => ({ ...s, activeShell: a.shellId, selection: a.selection }),
  SET_LOADING: (s, a) => ({ ...s, loading: { ...s.loading, [a.resource]: a.loading } }),
  SET_ERROR: (s, a) => setResourceError(s, a.resource, a.error),
  MERGE_STATE: (s, a) => ({ ...s, ...a.patch }),
  APPEND_OUTPUT: appendRunOutput,
  APPLY_RUN_STATUS: applyRunStatus,
  SET_TRIGGER_FIRINGS: (s, a) => ({ ...s, triggerFirings: { ...s.triggerFirings, [a.triggerId]: a.firings } }),
  REMOVE_TRIGGER: (s, a) => ({ ...s, triggers: s.triggers.filter((t) => t.trigger.id !== a.id) }),
  SET_HUB_STATUS: (s, a) => ({
    ...s,
    hubTelemetry: { ...s.hubTelemetry, [a.hub]: a.status, lastEventAt: new Date().toISOString(), lastError: a.error ?? s.hubTelemetry.lastError },
  }),
  SET_SANDBOX_MODE: (s, a) => ({ ...s, sandboxMode: a.mode }),
  SET_PALETTE_OPEN: (s, a) => ({ ...s, commandPaletteOpen: a.open }),
  SET_GOAL_MODAL_OPEN: (s, a) => ({ ...s, goalModalOpen: a.open }),
  MERGE_HUB_SURFACE: (s, a) => ({
    ...s,
    hubSurface: { ...(s.hubSurface ?? createInitialHubSurfaceState()), ...a.patch },
  }),
  MERGE_STUDIO_SURFACE: (s, a) => ({
    ...s,
    studioSurface: { ...(s.studioSurface ?? createInitialStudioSurfaceState()), ...a.patch },
  }),
  MERGE_HARNESS_SURFACE: (s, a) => {
    const base = s.harness ?? createInitialHarnessSurfaceState();
    const patch = typeof a.patch === 'function' ? a.patch(base) : a.patch;
    return { ...s, harness: { ...base, ...patch } };
  },
  ADD_TOAST: (s, a) => ({ ...s, toasts: [...s.toasts.slice(-4), a.toast] }),
  DISMISS_TOAST: (s, a) => ({ ...s, toasts: s.toasts.filter((t) => t.id !== a.id) }),
};

export function factoryReducer(state: FactoryState, action: StoreAction): FactoryState {
  const handler = HANDLERS[action.type] as (s: FactoryState, a: StoreAction) => FactoryState;
  return handler(state, action);
}
