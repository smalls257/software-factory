import type {
  AttentionItem,
  Trigger,
  TriggerDraftBody,
  TriggerFiring,
  TriggerOverview,
} from '../core/executionTypes';
import type {
  AgentContainerInfo,
  AgentContainerSettings,
  ServiceHealth,
} from '../core/platformTypes';
import { buildQuery, requestJson } from './httpClient';

export const orchestratorOpsApi = {
  listProjectTriggers(projectId: string): Promise<TriggerOverview[]> {
    return requestJson<TriggerOverview[]>(`/api/projects/${projectId}/triggers`);
  },
  createTrigger(projectId: string, body: TriggerDraftBody): Promise<Trigger> {
    return requestJson<Trigger>(`/api/projects/${projectId}/triggers`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  updateTrigger(id: string, patch: Partial<TriggerDraftBody>): Promise<Trigger> {
    return requestJson<Trigger>(`/api/triggers/${id}`, { method: 'PATCH', body: JSON.stringify(patch) });
  },
  pauseTrigger(id: string): Promise<Trigger> {
    return requestJson<Trigger>(`/api/triggers/${id}/pause`, { method: 'POST' });
  },
  resumeTrigger(id: string): Promise<Trigger> {
    return requestJson<Trigger>(`/api/triggers/${id}/resume`, { method: 'POST' });
  },
  fireTrigger(id: string, eventFields?: Record<string, string>, idempotencyKey?: string): Promise<TriggerFiring> {
    return requestJson<TriggerFiring>(`/api/triggers/${id}/fire`, {
      method: 'POST',
      body: JSON.stringify({ event_fields: eventFields ?? {}, idempotency_key: idempotencyKey ?? null }),
    });
  },
  listTriggerFirings(id: string, limit = 20): Promise<TriggerFiring[]> {
    return requestJson<TriggerFiring[]>(`/api/triggers/${id}/firings${buildQuery({ limit })}`);
  },
  approveTriggerFiring(triggerId: string, firingId: string): Promise<void> {
    return requestJson<void>(`/api/triggers/${triggerId}/firings/${firingId}/approve`, { method: 'POST' });
  },
  rejectTriggerFiring(triggerId: string, firingId: string): Promise<void> {
    return requestJson<void>(`/api/triggers/${triggerId}/firings/${firingId}/reject`, { method: 'POST' });
  },
  deleteTrigger(id: string): Promise<void> {
    return requestJson<void>(`/api/triggers/${id}`, { method: 'DELETE' });
  },
  listAttention(params?: { resolved?: boolean; eventType?: string; taskId?: string; limit?: number }): Promise<AttentionItem[]> {
    return requestJson<AttentionItem[]>(`/api/attention${buildQuery(params ?? {})}`);
  },
  resolveAttention(id: string): Promise<void> {
    return requestJson<void>(`/api/attention/${id}/resolve`, { method: 'POST' });
  },
  listAgentContainers(): Promise<AgentContainerInfo[]> {
    return requestJson<AgentContainerInfo[]>('/api/agent-containers');
  },
  killAgentContainer(name: string): Promise<{ killed: string }> {
    return requestJson<{ killed: string }>(`/api/agent-containers/${encodeURIComponent(name)}`, { method: 'DELETE' });
  },
  cleanupAgentContainers(): Promise<{ killed: number; containers: string[] }> {
    return requestJson<{ killed: number; containers: string[] }>('/api/agent-containers/cleanup', { method: 'POST' });
  },
  getAgentContainerSettings(): Promise<AgentContainerSettings> {
    return requestJson<AgentContainerSettings>('/api/agent-containers/settings');
  },
  updateAgentContainerSettings(maxConcurrentAgentContainers: number): Promise<AgentContainerSettings> {
    return requestJson<AgentContainerSettings>('/api/agent-containers/settings', {
      method: 'PUT',
      body: JSON.stringify({ maxConcurrentAgentContainers }),
    });
  },
  getGitHubTree(owner: string, repoName: string): Promise<unknown> {
    return requestJson(`/api/github/${encodeURIComponent(owner)}/${encodeURIComponent(repoName)}/tree`);
  },
  getAgentsMd(owner: string, repoName: string, path?: string): Promise<{ path: string; content: string; sha: string | null }> {
    return requestJson(`/api/github/${encodeURIComponent(owner)}/${encodeURIComponent(repoName)}/agents-md${buildQuery({ path })}`);
  },
  createAgentsMdPr(owner: string, repoName: string, body: { content: string; sha?: string | null }, path?: string): Promise<{ prUrl: string }> {
    return requestJson(`/api/github/${encodeURIComponent(owner)}/${encodeURIComponent(repoName)}/agents-md-pr${buildQuery({ path })}`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  getHealth(): Promise<ServiceHealth> {
    return requestJson<ServiceHealth>('/health');
  },
};
