import type {
  AgentAnalyticsResponse,
  CompileContextInput,
  CompiledContextPreview,
  CreateMemoryInput,
  GitHubAuthSettings,
  HelperChatResponse,
  LocalRuntimeStatus,
  MemoryRecord,
  MemorySearchInput,
  OperationalMetrics,
  PlatformRuntimeSettings,
  ProviderAuthStatus,
  QualitySnapshot,
} from '../core/harnessTypes';
import { buildQuery, requestJson } from './httpClient';

const enc = (value: string) => encodeURIComponent(value);

export const harnessApi = {
  getOperationalMetrics(): Promise<OperationalMetrics> {
    return requestJson<OperationalMetrics>('/api/analytics/metrics');
  },
  getAgentAnalytics(days = 7): Promise<AgentAnalyticsResponse> {
    return requestJson<AgentAnalyticsResponse>(`/api/analytics/agents${buildQuery({ days })}`);
  },
  listProjectQuality(projectId: string, limit = 10): Promise<QualitySnapshot[]> {
    return requestJson<QualitySnapshot[]>(`/api/quality/project/${enc(projectId)}${buildQuery({ limit })}`);
  },
  getPlatformSettings(): Promise<PlatformRuntimeSettings> {
    return requestJson<PlatformRuntimeSettings>('/api/settings/platform');
  },
  async updatePlatformSettings(body: PlatformRuntimeSettings): Promise<void> {
    // The engine list is the server's catalog, read-only here; only the chosen defaults go back.
    const { engines: _catalog, ...editable } = body;
    await requestJson<unknown>('/api/settings/platform', {
      method: 'PUT',
      body: JSON.stringify(editable),
    });
  },
  async getLocalRuntimeStatus(): Promise<LocalRuntimeStatus> {
    const raw = await requestJson<Omit<LocalRuntimeStatus, 'useLocalCliForChat'> & { useLocalCliForChat?: boolean }>(
      '/api/settings/local-runtime',
    );
    return { ...raw, useLocalCliForChat: Boolean(raw.useLocalCliForChat) };
  },
  async updateLocalRuntimeStatus(body: { useLocalCliForChat: boolean }): Promise<void> {
    await requestJson<unknown>('/api/settings/local-runtime', {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  getGitHubAuthSettings(): Promise<GitHubAuthSettings> {
    return requestJson<GitHubAuthSettings>('/api/settings/github-auth');
  },
  getProviderAuthStatus(providerId: string): Promise<ProviderAuthStatus> {
    return requestJson<ProviderAuthStatus>(`/context-api/providers/${enc(providerId)}/auth-status`);
  },
  compileContext(body: CompileContextInput): Promise<CompiledContextPreview> {
    return requestJson<CompiledContextPreview>('/context-api/context/compile', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  searchMemories(body: MemorySearchInput): Promise<MemoryRecord[]> {
    return requestJson<MemoryRecord[]>('/context-api/memories/search', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  createMemory(body: CreateMemoryInput): Promise<MemoryRecord> {
    return requestJson<MemoryRecord>('/context-api/memories', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  updateMemory(
    id: string,
    body: { content?: string; confidence?: number; memory_type?: string },
  ): Promise<MemoryRecord> {
    return requestJson<MemoryRecord>(`/context-api/memories/${enc(id)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  deleteMemory(id: string): Promise<void> {
    return requestJson<void>(`/context-api/memories/${enc(id)}`, { method: 'DELETE' });
  },
  sendHelperChat(body: {
    message: string;
    context?: string;
  }): Promise<HelperChatResponse> {
    return requestJson<HelperChatResponse>('/api/helper/chat', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
};
