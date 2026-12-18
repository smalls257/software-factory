import type { Dispatch } from 'react';
import { contextApi } from '../api/contextApi';
import { contextPlatformApi } from '../api/contextPlatformApi';
import { harnessApi } from '../api/harnessApi';
import { ApiError } from '../api/httpClient';
import { orchestratorApi } from '../api/orchestratorApi';
import { orchestratorOpsApi } from '../api/orchestratorOpsApi';
import type { RerunStart } from '../core/executionTypes';
import type { CutPinRequest, LoopDefinition, PinRecord } from '../core/catalogTypes';
import type {
  GitHubAuthSettings, LocalRuntimeStatus, PlatformRuntimeSettings, ProviderAuthStatus, RunsFilterParams,
} from '../core/harnessTypes';
import type { SecretReadinessSurface } from '../core/secretReadiness';
import { toast, toErrorPayload, tracked } from './storeActions';
import { buildContextWorkbenchActions } from './storeContextWorkbenchActions';
import type { HarnessPatch, StoreAction } from './storeReducer';

function mergeToggledLocalRuntime(prev: LocalRuntimeStatus | null | undefined, useLocalCliForChat: boolean): LocalRuntimeStatus {
  return {
    bridgeReachable: prev?.bridgeReachable ?? false, cliInstalled: prev?.cliInstalled ?? false,
    version: prev?.version ?? null, bridgeUrl: prev?.bridgeUrl ?? '', useLocalCliForChat,
  };
}

async function loadOptionalResource<T>(
  dispatch: Dispatch<StoreAction>,
  resource: 'settings' | 'github' | 'analytics',
  endpoint: string,
  loader: () => Promise<T>,
  onLoaded: (value: T) => void,
): Promise<T | null> {
  try {
    const value = await loader();
    onLoaded(value);
    return value;
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    dispatch({ type: 'SET_ERROR', resource, error: toErrorPayload(err, endpoint) });
    return null;
  }
}

export type LoopValidationOutcome =
  | { ok: true; content_hash: string; node_count: number }
  | { ok: false; error: string };

export function buildHarnessActions(dispatch: Dispatch<StoreAction>) {
  const mergeHarness = (patch: HarnessPatch) => dispatch({ type: 'MERGE_HARNESS_SURFACE', patch });
  const workbench = buildContextWorkbenchActions(dispatch);

  const refreshRunsAndTasks = async () => {
    const [runs, tasks] = await Promise.all([orchestratorApi.listRuns({ limit: 50 }), orchestratorApi.listTasks({ limit: 100 })]);
    dispatch({ type: 'MERGE_STATE', patch: { runs, tasks } });
  };

  return {
    ...workbench,
    async refreshPlatformSettings(): Promise<void> {
      await loadOptionalResource(dispatch, 'settings', '/api/settings/platform', () => harnessApi.getPlatformSettings(), (platformSettings) => {
        mergeHarness({ platformSettings });
        if (platformSettings?.defaultSandboxMode) dispatch({ type: 'SET_SANDBOX_MODE', mode: platformSettings.defaultSandboxMode });
      });
    },
    refreshLocalRuntimeStatus: (): Promise<LocalRuntimeStatus | null> =>
      loadOptionalResource(dispatch, 'settings', '/api/settings/local-runtime', () => harnessApi.getLocalRuntimeStatus(), (localRuntime) => mergeHarness({ localRuntime })),
    refreshGitHubAuthSettings: (): Promise<GitHubAuthSettings | null> =>
      loadOptionalResource(dispatch, 'github', '/api/settings/github-auth', () => harnessApi.getGitHubAuthSettings(), (githubAuth) => mergeHarness({ githubAuth })),
    refreshSecretReadiness: async (): Promise<SecretReadinessSurface | null> => {
      try {
        const [requirements, workers] = await Promise.all([contextPlatformApi.listSecretRequirements(), orchestratorApi.listWorkerReadiness()]);
        mergeHarness({ secretReadiness: { requirements, workers } });
        return { requirements, workers };
      } catch (err) {
        dispatch({ type: 'SET_ERROR', resource: 'settings', error: toErrorPayload(err, '/api/workers/readiness') });
        return null;
      }
    },
    toggleLocalCliForChat: (useLocalCliForChat: boolean): Promise<boolean> =>
      tracked(dispatch, 'settings', '/api/settings/local-runtime',
        () => harnessApi.updateLocalRuntimeStatus({ useLocalCliForChat }),
        () => {
          mergeHarness((prev) => ({ localRuntime: mergeToggledLocalRuntime(prev.localRuntime, useLocalCliForChat) }));
          toast(dispatch, 'success', useLocalCliForChat
            ? 'Studio chat routed to Local Host CLI (Enterprise SSO)'
            : 'Studio chat routed to Container Runtime');
        }),
    async checkProviderAuth(providerId: string): Promise<ProviderAuthStatus | null> {
      let status: ProviderAuthStatus | null = null;
      await tracked(dispatch, 'providers', `/context-api/providers/${providerId}/auth-status`,
        () => harnessApi.getProviderAuthStatus(providerId),
        (res) => {
          status = res;
          mergeHarness((prev) => ({ providerAuth: { ...(prev.providerAuth ?? {}), [providerId]: res } }));
          const ready = res.bridge_reachable && res.cli_installed;
          toast(dispatch, ready ? 'success' : 'info', ready ? `Verified auth for ${providerId}` : `Bridge offline for ${providerId}`);
        });
      return status;
    },
    async refreshFleetMetrics(): Promise<void> {
      await loadOptionalResource(dispatch, 'analytics', '/api/analytics/metrics',
        () => harnessApi.getOperationalMetrics(), (operationalMetrics) => mergeHarness({ operationalMetrics }));
    },
    async queryRunsHistory(params: RunsFilterParams): Promise<void> {
      await tracked(dispatch, 'runs', '/api/runs', () => Promise.all([
        orchestratorApi.listRunsPaged(params),
        orchestratorApi.listTasks({ projectId: params.projectId, limit: Math.max(100, params.limit ?? 100) }),
      ]), ([paged, tasks]) => {
        dispatch({ type: 'MERGE_STATE', patch: { runs: paged.items, tasks, runsTotal: paged.total, runsPage: paged.page, runsQuery: params } });
      });
    },
    requeueTask: (taskId: string, startFrom: RerunStart): Promise<boolean> =>
      tracked(dispatch, 'tasks', `/api/tasks/${taskId}/requeue`, async () => {
        await orchestratorApi.requeueTask(taskId, startFrom);
        await refreshRunsAndTasks();
      }, () => toast(dispatch, 'success', 'Task requeued')),
    retryEscalatedTask: (taskId: string): Promise<boolean> =>
      tracked(dispatch, 'tasks', `/api/tasks/${taskId}/retry-from-escalation`, async () => {
        await orchestratorApi.retryFromEscalation(taskId);
        await refreshRunsAndTasks();
      }, () => toast(dispatch, 'success', 'Escalated task retried')),
    releaseHeldTasks: (projectId: string): Promise<boolean> =>
      tracked(dispatch, 'tasks', `/api/projects/${projectId}/queue-tasks`, async () => {
        await orchestratorApi.releaseHeldTasks(projectId);
        const tasks = await orchestratorApi.listTasks({ limit: 100 });
        dispatch({ type: 'MERGE_STATE', patch: { tasks } });
      }, () => toast(dispatch, 'success', 'Released held tasks')),
    async validatePinDryRun(body: CutPinRequest): Promise<PinRecord | null> {
      dispatch({ type: 'SET_LOADING', resource: 'pins', loading: true });
      try {
        const pin = await contextApi.cutPin(body, true);
        dispatch({ type: 'SET_ERROR', resource: 'pins', error: null });
        dispatch({ type: 'MERGE_STUDIO_SURFACE', patch: { dryRunPin: pin, dryRunError: null } });
        toast(dispatch, 'success', `Validated pin closure (${pin.closure?.nodes?.length ?? 0} nodes)`);
        return pin;
      } catch (err) {
        const payload = toErrorPayload(err, '/context-api/pins?dry_run=true');
        dispatch({ type: 'SET_ERROR', resource: 'pins', error: payload });
        dispatch({ type: 'MERGE_STUDIO_SURFACE', patch: { dryRunPin: null, dryRunError: payload.detail } });
        toast(dispatch, 'error', payload.detail);
        return null;
      } finally {
        dispatch({ type: 'SET_LOADING', resource: 'pins', loading: false });
      }
    },
    async validateLoopDefinition(body: LoopDefinition): Promise<LoopValidationOutcome> {
      try {
        const verdict = await contextApi.validateLoopDefinition(body);
        return { ok: true, ...verdict };
      } catch (err) {
        const detail = toErrorPayload(err, '/context-api/loops/validate').detail;
        toast(dispatch, 'error', detail);
        return { ok: false, error: detail };
      }
    },
    async loadComparisonPin(pinId: string): Promise<PinRecord | null> {
      let loaded: PinRecord | null = null;
      await tracked(dispatch, 'pins', `/context-api/pins/${pinId}`, () => contextApi.getPin(pinId), (comparePin) => {
        loaded = comparePin;
        dispatch({ type: 'MERGE_STUDIO_SURFACE', patch: { comparePin } });
      });
      return loaded;
    },
    async refreshFleetTelemetry(projectId?: string | null): Promise<void> {
      await tracked(dispatch, 'analytics', '/api/analytics/metrics', async () => {
        const [operationalMetrics, agentAnalytics, qualitySnapshots] = await Promise.all([
          harnessApi.getOperationalMetrics(),
          harnessApi.getAgentAnalytics(7),
          projectId ? harnessApi.listProjectQuality(projectId) : Promise.resolve(null),
        ]);
        return { operationalMetrics, agentAnalytics, qualitySnapshots };
      }, ({ operationalMetrics, agentAnalytics, qualitySnapshots }) => {
        mergeHarness((prev) => ({
          operationalMetrics, agentAnalytics,
          qualitySnapshots: qualitySnapshots ?? prev.qualitySnapshots,
        }));
      });
    },
    savePlatformSettings: (body: PlatformRuntimeSettings): Promise<boolean> =>
      tracked(dispatch, 'settings', '/api/settings/platform', () => harnessApi.updatePlatformSettings(body), () => {
        mergeHarness({ platformSettings: body });
        dispatch({ type: 'SET_SANDBOX_MODE', mode: body.defaultSandboxMode });
        toast(dispatch, 'success', 'Platform settings saved');
      }),
    cleanupContainers: (): Promise<boolean> =>
      tracked(dispatch, 'agentContainers', '/api/agent-containers/cleanup', async () => {
        const cleaned = await orchestratorOpsApi.cleanupAgentContainers();
        const agentContainers = await orchestratorOpsApi.listAgentContainers();
        return { cleaned, agentContainers };
      }, ({ cleaned, agentContainers }) => {
        dispatch({ type: 'MERGE_STATE', patch: { agentContainers } });
        toast(dispatch, 'success', `Cleaned up ${cleaned.killed} container(s)`);
      }),
  };
}

export type HarnessActions = ReturnType<typeof buildHarnessActions>;
