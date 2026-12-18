import type {
  CreateProjectRequest, FactoryTask, PrSummary, Project,
  Run, RunCycle, RunOutputChunk, RunStep, RunTreeNode, SubmitRunRequest, SubmitRunResponse,
} from '../core/executionTypes';
import type { RerunStart } from '../core/executionTypes';
import type { KeptSandboxOutcome } from '../core/keptSandbox';
import type { PagedRunsResponse, RunsFilterParams } from '../core/harnessTypes';
import type { UpdateProjectConfigRequest } from '../core/studioTypes';
import type { WorkerReadiness } from '../core/secretReadiness';
import { buildQuery, requestJson } from './httpClient';

async function fetchRunsPaged(params?: RunsFilterParams): Promise<PagedRunsResponse> {
  const query = buildQuery({
    taskId: params?.taskId,
    status: params?.status,
    projectId: params?.projectId,
    loopRef: params?.loopRef,
    search: params?.search,
    page: params?.page,
    limit: params?.limit,
  });
  const res = await requestJson<Run[] | Partial<PagedRunsResponse>>(`/api/runs${query}`);
  if (Array.isArray(res)) {
    return { items: res, total: res.length, page: params?.page ?? 1, limit: params?.limit ?? (res.length || 25) };
  }
  const items = res.items ?? [];
  return {
    items,
    total: res.total ?? items.length,
    page: res.page ?? params?.page ?? 1,
    limit: res.limit ?? params?.limit ?? 25,
  };
}

export const orchestratorApi = {
  listWorkerReadiness(): Promise<WorkerReadiness[]> {
    return requestJson<WorkerReadiness[]>('/api/workers/readiness');
  },
  listProjects(status?: string): Promise<Project[]> {
    return requestJson<Project[]>(`/api/projects${buildQuery({ status })}`);
  },
  createProject(body: CreateProjectRequest): Promise<Project> {
    return requestJson<Project>('/api/projects', { method: 'POST', body: JSON.stringify(body) });
  },
  updateProjectConfig(id: string, body: UpdateProjectConfigRequest): Promise<Project> {
    return requestJson<Project>(`/api/projects/${encodeURIComponent(id)}/config`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  addProjectRepo(
    projectId: string,
    body: { repo: string; repoUrl?: string; techStack?: string; conventions?: string },
  ): Promise<void> {
    return requestJson<void>(`/api/projects/${projectId}/repos`, { method: 'POST', body: JSON.stringify(body) });
  },
  removeProjectRepo(projectId: string, repo: string): Promise<void> {
    return requestJson<void>(`/api/projects/${projectId}/repos/${encodeURIComponent(repo)}`, { method: 'DELETE' });
  },
  releaseHeldTasks(projectId: string): Promise<unknown> {
    return requestJson<unknown>(`/api/projects/${encodeURIComponent(projectId)}/queue-tasks`, { method: 'POST' });
  },
  async listRuns(params?: RunsFilterParams): Promise<Run[]> {
    const paged = await fetchRunsPaged(params);
    return paged.items;
  },
  listRunsPaged(params?: RunsFilterParams): Promise<PagedRunsResponse> {
    return fetchRunsPaged(params);
  },
  getRun(id: string): Promise<Run> {
    return requestJson<Run>(`/api/runs/${id}`);
  },
  submitRun(body: SubmitRunRequest): Promise<SubmitRunResponse> {
    return requestJson<SubmitRunResponse>('/api/runs', { method: 'POST', body: JSON.stringify(body) });
  },
  getRunTree(id: string): Promise<RunTreeNode> {
    return requestJson<RunTreeNode>(`/api/runs/${id}/tree`);
  },
  getRunSteps(id: string): Promise<RunStep[]> {
    return requestJson<RunStep[]>(`/api/runs/${id}/steps`);
  },
  getRunCycles(id: string): Promise<RunCycle[]> {
    return requestJson<RunCycle[]>(`/api/runs/${id}/cycles`);
  },
  getRunOutput(id: string, after = 0): Promise<{ chunks: RunOutputChunk[]; lastSeq: number; total?: number }> {
    return requestJson<{ chunks: RunOutputChunk[]; lastSeq: number; total?: number }>(`/api/runs/${id}/output${buildQuery({ after })}`);
  },
  approveGate(id: string, comment?: string): Promise<void> {
    return requestJson<void>(`/api/runs/${id}/approve-gate`, {
      method: 'POST',
      body: JSON.stringify({ comment: comment ?? null }),
    });
  },
  rejectGate(id: string, comment?: string): Promise<void> {
    return requestJson<void>(`/api/runs/${id}/reject-gate`, {
      method: 'POST',
      body: JSON.stringify({ comment: comment ?? null }),
    });
  },
  cancelRun(id: string): Promise<void> {
    return requestJson<void>(`/api/runs/${id}`, { method: 'DELETE' });
  },
  releaseKeptSandbox(id: string): Promise<{ outcome: KeptSandboxOutcome; name: string }> {
    return requestJson(`/api/runs/${id}/release-kept-sandbox`, { method: 'POST' });
  },
  rewindRun(id: string, stepId: string, startNode: string): Promise<{ newRunId: string; sourceRunId: string; source: string }> {
    return requestJson(`/api/runs/${id}/rewind`, {
      method: 'POST',
      body: JSON.stringify({ stepId, startNode }),
    });
  },
  getRunPrSummary(id: string): Promise<PrSummary | null> {
    return requestJson<PrSummary | null>(`/api/runs/${id}/pr-summary`);
  },
  listTasks(params?: { projectId?: string; status?: string; limit?: number }): Promise<FactoryTask[]> {
    return requestJson<FactoryTask[]>(`/api/tasks${buildQuery(params ?? {})}`);
  },
  requeueTask(id: string, startFrom: RerunStart): Promise<void> {
    return requestJson<void>(`/api/tasks/${id}/requeue`, { method: 'POST', body: JSON.stringify({ startFrom }) });
  },
  retryFromEscalation(id: string): Promise<void> {
    return requestJson<void>(`/api/tasks/${encodeURIComponent(id)}/retry-from-escalation`, { method: 'POST' });
  },
};
