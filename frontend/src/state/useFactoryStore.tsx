import React, { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef } from 'react';
import { contextApi } from '../api/contextApi';
import { contextPlatformApi } from '../api/contextPlatformApi';
import { orchestratorApi } from '../api/orchestratorApi';
import { orchestratorOpsApi } from '../api/orchestratorOpsApi';
import { createRealtimeClient, type RealtimeClient } from '../api/realtimeClient';
import type { SandboxMode } from '../core/platformTypes';
import type { SelectionState, ShellId } from '../core/shellTypes';
import { buildShellUrl, parseShellRoute } from '../core/urlRouting';
import { buildExecutionActions, tracked } from './storeActions';
import { buildHarnessActions } from './storeHarnessActions';
import { buildPlatformActions } from './storePlatformActions';
import { createInitialFactoryState, factoryReducer } from './storeReducer';
import { buildRegistryActions } from './storeRegistryActions';
import { buildStudioActions } from './storeStudioActions';
import type { FactoryActions, FactoryContextValue, ResourceKey } from './storeTypes';

const FactoryContext = createContext<FactoryContextValue | null>(null);

export const FactoryProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const initialRoute = useMemo(() => {
    if (typeof window === 'undefined') return parseShellRoute('/sessions', '');
    return parseShellRoute(window.location.pathname, window.location.search);
  }, []);

  const [state, dispatch] = useReducer(
    factoryReducer,
    initialRoute,
    (r) => createInitialFactoryState(r.shellId, r.selection),
  );
  const realtimeRef = useRef<RealtimeClient | null>(null);
  const selectionRef = useRef(state.selection);
  selectionRef.current = state.selection;

  const execActions = useMemo(() => buildExecutionActions(dispatch), []);
  const platActions = useMemo(() => buildPlatformActions(dispatch), []);
  const hubActions = useMemo(() => buildRegistryActions(dispatch), []);
  const studioActions = useMemo(() => buildStudioActions(dispatch), []);
  const harnessActions = useMemo(() => buildHarnessActions(dispatch), []);

  const refreshAll = useCallback(async () => {
    await Promise.all([
      tracked(dispatch, 'projects', '/api/projects', () => orchestratorApi.listProjects(),
        (projects) => dispatch({ type: 'MERGE_STATE', patch: { projects } })),
      tracked(dispatch, 'runs', '/api/runs', () => orchestratorApi.listRunsPaged({ limit: 50 }),
        (paged) => dispatch({ type: 'MERGE_STATE', patch: { runs: paged.items, runsTotal: paged.total, runsPage: paged.page } })),
      tracked(dispatch, 'tasks', '/api/tasks', () => orchestratorApi.listTasks({ limit: 100 }),
        (tasks) => dispatch({ type: 'MERGE_STATE', patch: { tasks } })),
      execActions.refreshAttention(),
      tracked(dispatch, 'loops', '/context-api/loops', () => contextApi.listLoops(),
        (loops) => dispatch({ type: 'MERGE_STATE', patch: { loops } })),
      tracked(dispatch, 'agentDefinitions', '/context-api/agent-definitions', () => contextApi.listAgentDefinitions(),
        (agentDefinitions) => dispatch({ type: 'MERGE_STATE', patch: { agentDefinitions } })),
      tracked(dispatch, 'agentProfiles', '/context-api/agents', () => contextApi.listAgentProfiles(),
        (agentProfiles) => dispatch({ type: 'MERGE_STATE', patch: { agentProfiles } })),
      tracked(dispatch, 'catalogNodes', '/context-api/api/catalog/nodes', () => contextPlatformApi.listCatalogNodes(),
        (catalogNodes) => dispatch({ type: 'MERGE_STATE', patch: { catalogNodes } })),
      tracked(dispatch, 'mcpServers', '/context-api/api/mcp-servers', () => contextPlatformApi.listMcpServers(),
        (mcpServers) => dispatch({ type: 'MERGE_STATE', patch: { mcpServers } })),
      tracked(dispatch, 'tools', '/context-api/api/tools', () => contextPlatformApi.listTools(),
        (tools) => dispatch({ type: 'MERGE_STATE', patch: { tools } })),
      tracked(dispatch, 'stateFields', '/context-api/api/state-fields', () => contextPlatformApi.listStateFields(),
        (stateFields) => dispatch({ type: 'MERGE_STATE', patch: { stateFields } })),
      tracked(dispatch, 'providers', '/context-api/providers', () => contextPlatformApi.listProviders(),
        (providers) => dispatch({ type: 'MERGE_STATE', patch: { providers } })),
      tracked(dispatch, 'agentContainers', '/api/agent-containers', async () => {
        const [agentContainers, containerSettings] = await Promise.all([
          orchestratorOpsApi.listAgentContainers(),
          orchestratorOpsApi.getAgentContainerSettings(),
        ]);
        return { agentContainers, containerSettings };
      }, (d) => dispatch({ type: 'MERGE_STATE', patch: d })),
      tracked(dispatch, 'settings', '/context-api/api/platform-settings/default-loop-template',
        () => contextPlatformApi.getDefaultLoopTemplate(),
        (res) => dispatch({ type: 'MERGE_STATE', patch: { defaultLoopTemplate: res.name } })),
      tracked(dispatch, 'health', '/health', async () => {
        const [orchestratorHealth, contextHealth] = await Promise.all([
          orchestratorOpsApi.getHealth(),
          contextPlatformApi.getHealth(),
        ]);
        return { orchestratorHealth, contextHealth };
      }, (h) => dispatch({ type: 'MERGE_STATE', patch: h })),
      hubActions.refreshRegistry(),
      hubActions.refreshObservability(),
      hubActions.refreshGitHubStatus(),
      harnessActions.refreshPlatformSettings(),
      harnessActions.refreshLocalRuntimeStatus(),
      harnessActions.refreshGitHubAuthSettings(),
      harnessActions.refreshSecretReadiness(),
      harnessActions.refreshFleetMetrics(),
    ]);
  }, [execActions, hubActions, harnessActions]);

  useEffect(() => { void refreshAll(); }, [refreshAll]);

  useEffect(() => {
    const client = createRealtimeClient({
      onStatusChange: (hub, status, error) => dispatch({ type: 'SET_HUB_STATUS', hub, status, error }),
      onRunStatusChanged: (p) => dispatch({ type: 'APPLY_RUN_STATUS', ...p }),
      onGateWaiting: (p) => {
        dispatch({ type: 'APPLY_RUN_STATUS', runId: p.runId, status: 'WaitingGate' });
        void execActions.refreshAttention();
        if (selectionRef.current.runId === p.runId) void execActions.refreshRunDetail(p.runId);
      },
      onNodeStatusChanged: (p) => { if (selectionRef.current.runId === p.runId) void execActions.refreshRunDetail(p.runId); },
      onOutputProduced: (p) => dispatch({ type: 'APPEND_OUTPUT', ...p }),
      onPrUrlSaved: (p) => dispatch({ type: 'APPLY_RUN_STATUS', runId: p.runId, prUrl: p.prUrl }),
      onTaskStatusChanged: () => void tracked(dispatch, 'tasks', '/api/tasks', () => orchestratorApi.listTasks({ limit: 100 }),
        (tasks) => dispatch({ type: 'MERGE_STATE', patch: { tasks } })),
    });
    realtimeRef.current = client;
    void client.start();
    return () => { void client.dispose(); };
  }, [execActions]);

  useEffect(() => {
    void realtimeRef.current?.subscribeProject(state.selection.projectId);
    if (state.selection.projectId) {
      void execActions.refreshProjectScope(state.selection.projectId);
    }
  }, [state.selection.projectId, execActions]);

  useEffect(() => {
    void realtimeRef.current?.subscribeRun(state.selection.runId);
    if (state.selection.runId) void execActions.refreshRunDetail(state.selection.runId);
  }, [state.selection.runId, execActions]);

  useEffect(() => {
    if (state.selection.loopName) {
      void platActions.refreshLoopDetail(state.selection.loopName, state.selection.loopVersion ?? undefined);
    }
  }, [state.selection.loopName, state.selection.loopVersion, platActions]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const nextUrl = buildShellUrl(state.activeShell, state.selection);
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (currentUrl !== nextUrl) window.history.pushState(null, '', nextUrl);
  }, [state.activeShell, state.selection]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onPopState = () => {
      const parsed = parseShellRoute(window.location.pathname, window.location.search);
      dispatch({ type: 'SET_ROUTE', shellId: parsed.shellId, selection: parsed.selection });
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  const actions = useMemo<FactoryActions>(() => {
    const { refreshAttention: _ra, refreshProjectScope: _rps, refreshRunDetail: _rrd, ...publicExecActions } = execActions;
    return {
      switchShell: (shellId: ShellId) => dispatch({ type: 'SET_SHELL', shellId }),
      updateSelection: (patch: Partial<SelectionState>) => dispatch({ type: 'SET_SELECTION', patch }),
      setCommandPaletteOpen: (open: boolean) => dispatch({ type: 'SET_PALETTE_OPEN', open }),
      setGoalModalOpen: (open: boolean) => dispatch({ type: 'SET_GOAL_MODAL_OPEN', open }),
      dismissToast: (id: string) => dispatch({ type: 'DISMISS_TOAST', id }),
      clearError: (resource: ResourceKey) => dispatch({ type: 'SET_ERROR', resource, error: null }),
      switchSandboxMode: (mode: SandboxMode) => dispatch({ type: 'SET_SANDBOX_MODE', mode }),
      ...publicExecActions,
      ...platActions,
      hubActions,
      studioActions,
      harnessActions,
    };
  }, [execActions, platActions, hubActions, studioActions, harnessActions]);

  return <FactoryContext.Provider value={{ state, actions }}>{children}</FactoryContext.Provider>;
};

export function useFactory(): FactoryContextValue {
  const ctx = useContext(FactoryContext);
  if (!ctx) throw new Error('useFactory must be used inside FactoryProvider');
  return ctx;
}
