import type {
  ArtifactSource,
  LangfuseTestResult,
  ObservabilitySettings,
  RegistryPlugin,
  RegistryPrompt,
  RegistrySkill,
  UpsertArtifactSourceRequest,
  UpsertRegistryPluginRequest,
  UpsertRegistryPromptRequest,
  UpsertRegistrySkillRequest,
} from '../core/registrySourceTypes';
import { requestJson } from './httpClient';

const enc = (value: string) => encodeURIComponent(value);

export const registryApi = {
  listSources(): Promise<ArtifactSource[]> {
    return requestJson<ArtifactSource[]>('/context-api/api/sources');
  },
  createSource(body: UpsertArtifactSourceRequest): Promise<ArtifactSource> {
    return requestJson<ArtifactSource>('/context-api/api/sources', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  deleteSource(name: string): Promise<void> {
    return requestJson<void>(`/context-api/api/sources/${enc(name)}`, { method: 'DELETE' });
  },
  syncSource(name: string): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>(`/context-api/api/sources/${enc(name)}/sync`, {
      method: 'POST',
    });
  },
  listSkills(): Promise<RegistrySkill[]> {
    return requestJson<RegistrySkill[]>('/context-api/api/skills');
  },
  createSkill(body: UpsertRegistrySkillRequest): Promise<RegistrySkill> {
    return requestJson<RegistrySkill>('/context-api/api/skills', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  updateSkill(name: string, body: Partial<UpsertRegistrySkillRequest>): Promise<RegistrySkill> {
    return requestJson<RegistrySkill>(`/context-api/api/skills/${enc(name)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  deleteSkill(name: string): Promise<void> {
    return requestJson<void>(`/context-api/api/skills/${enc(name)}`, { method: 'DELETE' });
  },
  listPrompts(): Promise<RegistryPrompt[]> {
    return requestJson<RegistryPrompt[]>('/context-api/api/prompts');
  },
  createPrompt(body: UpsertRegistryPromptRequest): Promise<RegistryPrompt> {
    return requestJson<RegistryPrompt>('/context-api/api/prompts', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  updatePrompt(name: string, body: Partial<UpsertRegistryPromptRequest>): Promise<RegistryPrompt> {
    return requestJson<RegistryPrompt>(`/context-api/api/prompts/${enc(name)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  deletePrompt(name: string): Promise<void> {
    return requestJson<void>(`/context-api/api/prompts/${enc(name)}`, { method: 'DELETE' });
  },
  listPlugins(): Promise<RegistryPlugin[]> {
    return requestJson<RegistryPlugin[]>('/context-api/api/plugins');
  },
  createPlugin(body: UpsertRegistryPluginRequest): Promise<RegistryPlugin> {
    return requestJson<RegistryPlugin>('/context-api/api/plugins', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  deletePlugin(name: string): Promise<void> {
    return requestJson<void>(`/context-api/api/plugins/${enc(name)}`, { method: 'DELETE' });
  },
  togglePlugin(name: string): Promise<RegistryPlugin> {
    return requestJson<RegistryPlugin>(`/context-api/api/plugins/${enc(name)}/toggle`, {
      method: 'POST',
    });
  },
  getObservability(): Promise<ObservabilitySettings> {
    return requestJson<ObservabilitySettings>('/context-api/api/platform-settings/observability');
  },
  updateObservability(body: ObservabilitySettings): Promise<ObservabilitySettings> {
    return requestJson<ObservabilitySettings>('/context-api/api/platform-settings/observability', {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  testLangfuse(baseUrl?: string): Promise<LangfuseTestResult> {
    return requestJson<LangfuseTestResult>('/context-api/api/platform-settings/observability/test-langfuse', {
      method: 'POST',
      body: JSON.stringify(baseUrl ? { base_url: baseUrl } : {}),
    });
  },
};
