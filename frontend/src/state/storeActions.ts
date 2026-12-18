import type { Dispatch } from 'react';
import { ApiError } from '../api/httpClient';
import { orchestratorApi } from '../api/orchestratorApi';
import type { CreateProjectRequest, RunOutputChunk, SubmitRunRequest } from '../core/executionTypes';
import { buildKeptSandboxActions } from './storeKeptSandboxActions';
import type { StoreAction } from './storeReducer';
import { loadMoreTranscript, loadRunTranscript } from './storeRunOutput';
import { buildTriggerAndConvActions } from './storeTriggerActions';
import type { ResourceKey } from './storeTypes';

export function toErrorPayload(err: unknown, fallbackEndpoint: string) {
  if (err instanceof ApiError) return err.toPayload();
  const detail = err instanceof Error ? err.message : String(err);
  return new ApiError(0, fallbackEndpoint, detail).toPayload();
}

export function toast(dispatch: Dispatch<StoreAction>, tone: 'info' | 'success' | 'error', message: string) {
  dispatch({
    type: 'ADD_TOAST',
    toast: { id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, tone, message },
  });
}

export async function tracked<T>(
  dispatch: Dispatch<StoreAction>,
  resource: ResourceKey,
  endpoint: string,
  fn: () => Promise<T>,
  onSuccess: (value: T) => void,
): Promise<boolean> {
  dispatch({ type: 'SET_LOADING', resource, loading: true });
  try {
    const value = await fn();
    dispatch({ type: 'SET_ERROR', resource, error: null });
    onSuccess(value);
    return true;
  } catch (err) {
    dispatch({ type: 'SET_ERROR', resource, error: toErrorPayload(err, endpoint) });
    return false;
  } finally {
    dispatch({ type: 'SET_LOADING', resource, loading: false });
  }
}

export function buildExecutionActions(dispatch: Dispatch<StoreAction>) {
  const triggerAndConv = buildTriggerAndConvActions(dispatch);

  const refreshRunDetail = async (runId: string) => {
    await tracked(dispatch, 'runDetail', `/api/runs/${runId}`, async () => {
      const [run, steps, cycles, tree, prSummary, output] = await Promise.all([
        orchestratorApi.getRun(runId),
        orchestratorApi.getRunSteps(runId),
        orchestratorApi.getRunCycles(runId),
        orchestratorApi.getRunTree(runId),
        orchestratorApi.getRunPrSummary(runId),
        loadRunTranscript(runId),
      ]);
      return { run, steps, cycles, tree, prSummary, transcript: output };
    }, (d) => dispatch({
      type: 'MERGE_STATE',
      patch: {
        selectedRun: d.run,
        selectedRunSteps: d.steps,
        selectedRunCycles: d.cycles,
        selectedRunTree: d.tree,
        selectedRunPrSummary: d.prSummary,
        selectedRunOutput: d.transcript.chunks,
        selectedRunOutputTotal: d.transcript.total,
      },
    }));
  };

  const refreshProjectScope = async (projectId: string) => {
    await Promise.all([
      tracked(dispatch, 'tasks', '/api/tasks', () => orchestratorApi.listTasks({ projectId, limit: 100 }),
        (tasks) => dispatch({ type: 'MERGE_STATE', patch: { tasks } })),
      // Shares loadProjectTriggers' request ticket so a stale scope refresh cannot overwrite a newer project's list.
      triggerAndConv.loadProjectTriggers(projectId),
    ]);
  };

  return {
    ...triggerAndConv,
    refreshRunDetail,
    refreshProjectScope,
    async loadMoreRunOutput(runId: string, loadedSoFar: RunOutputChunk[]) {
      await tracked(dispatch, 'runDetail', `/api/runs/${runId}/output`, () => loadMoreTranscript(runId, loadedSoFar), (t) =>
        dispatch({ type: 'MERGE_STATE', patch: { selectedRunOutput: t.chunks, selectedRunOutputTotal: t.total } }));
    },
    async createProject(body: CreateProjectRequest) {
      let created = null;
      await tracked(dispatch, 'projects', '/api/projects', () => orchestratorApi.createProject(body), async (proj) => {
        created = proj;
        const projects = await orchestratorApi.listProjects();
        dispatch({ type: 'MERGE_STATE', patch: { projects } });
        dispatch({ type: 'SET_SELECTION', patch: { projectId: proj.id } });
        toast(dispatch, 'success', `Created project "${proj.name}"`);
      });
      return created;
    },
    async submitRun(body: SubmitRunRequest) {
      let resp = null;
      await tracked(dispatch, 'runs', '/api/runs', async () => {
        const submitted = await orchestratorApi.submitRun(body);
        const runs = await orchestratorApi.listRuns({ limit: 50 });
        return { submitted, runs };
      }, ({ submitted, runs }) => {
        resp = submitted;
        dispatch({ type: 'MERGE_STATE', patch: { runs } });
        dispatch({ type: 'SET_SELECTION', patch: { runId: submitted.run_id } });
        toast(dispatch, 'success', `Queued run ${submitted.run_id.slice(0, 8)}`);
      });
      return resp;
    },
    async approveGate(runId: string, comment?: string) {
      return tracked(dispatch, 'runDetail', `/api/runs/${runId}/approve-gate`, async () => {
        await orchestratorApi.approveGate(runId, comment);
        const [runs] = await Promise.all([
          orchestratorApi.listRuns({ limit: 50 }),
          refreshRunDetail(runId),
          triggerAndConv.refreshAttention(),
        ]);
        dispatch({ type: 'MERGE_STATE', patch: { runs } });
      }, () => toast(dispatch, 'success', 'Gate approved'));
    },
    async rejectGate(runId: string, comment?: string) {
      return tracked(dispatch, 'runDetail', `/api/runs/${runId}/reject-gate`, async () => {
        await orchestratorApi.rejectGate(runId, comment);
        const [runs] = await Promise.all([
          orchestratorApi.listRuns({ limit: 50 }),
          refreshRunDetail(runId),
          triggerAndConv.refreshAttention(),
        ]);
        dispatch({ type: 'MERGE_STATE', patch: { runs } });
      }, () => toast(dispatch, 'info', 'Gate rejected'));
    },
    async cancelRun(runId: string) {
      return tracked(dispatch, 'runDetail', `/api/runs/${runId}`, async () => {
        await orchestratorApi.cancelRun(runId);
        const [runs] = await Promise.all([
          orchestratorApi.listRuns({ limit: 50 }),
          refreshRunDetail(runId),
        ]);
        dispatch({ type: 'MERGE_STATE', patch: { runs } });
      }, () => toast(dispatch, 'info', 'Run cancelled'));
    },
    releaseKeptSandbox: buildKeptSandboxActions(dispatch, refreshRunDetail).releaseKeptSandbox,
    async rewindRun(runId: string, stepId: string, startNode: string) {
      let newRunId: string | null = null;
      await tracked(dispatch, 'runDetail', `/api/runs/${runId}/rewind`, async () => {
        const res = await orchestratorApi.rewindRun(runId, stepId, startNode);
        newRunId = res.newRunId;
        const runs = await orchestratorApi.listRuns({ limit: 50 });
        dispatch({ type: 'MERGE_STATE', patch: { runs } });
        dispatch({ type: 'SET_SELECTION', patch: { runId: res.newRunId } });
      }, () => toast(dispatch, 'success', `Rewound run to ${startNode}`));
      return newRunId;
    },
  };
}
