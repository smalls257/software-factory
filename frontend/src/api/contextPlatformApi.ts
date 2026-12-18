import type {
  CatalogNode,
  DiscoveryResult,
  FieldType,
  McpServer,
  McpTransport,
  NodeType,
  StateFieldDef,
  ToolDef,
} from '../core/catalogTypes';
import type {
  DefaultLoopTemplate,
  Provider,
  ServiceHealth,
  UpsertProviderRequest,
} from '../core/platformTypes';
import type { SecretRequirement } from '../core/secretReadiness';
import { buildQuery, requestJson } from './httpClient';

export interface McpServerCreateBody {
  name: string;
  description?: string;
  transport: McpTransport;
  command?: string | null;
  args?: string[];
  env_vars?: Record<string, string>;
  url?: string | null;
  headers?: Record<string, string>;
}

// env_vars and headers values are `secret://<name>` references; the service refuses literals.
export type McpServerUpdateBody = Partial<Omit<McpServerCreateBody, 'name' | 'transport'>>;

export const contextPlatformApi = {
  listSecretRequirements(): Promise<SecretRequirement[]> {
    return requestJson<SecretRequirement[]>('/context-api/secret-requirements');
  },
  listCatalogNodes(params?: { node_type?: NodeType; tags?: string; stack?: string }): Promise<CatalogNode[]> {
    return requestJson<CatalogNode[]>(`/context-api/api/catalog/nodes${buildQuery(params ?? {})}`);
  },
  createCatalogNode(body: Partial<CatalogNode> & { name: string; node_type: NodeType }): Promise<CatalogNode> {
    return requestJson<CatalogNode>('/context-api/api/catalog/nodes', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  updateCatalogNode(name: string, body: Partial<CatalogNode> & { change_summary?: string }): Promise<CatalogNode> {
    return requestJson<CatalogNode>(`/context-api/api/catalog/nodes/${encodeURIComponent(name)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  listMcpServers(isActive?: boolean): Promise<McpServer[]> {
    return requestJson<McpServer[]>(`/context-api/api/mcp-servers${buildQuery({ is_active: isActive })}`);
  },
  createMcpServer(body: McpServerCreateBody): Promise<McpServer> {
    return requestJson<McpServer>('/context-api/api/mcp-servers', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  updateMcpServer(name: string, body: McpServerUpdateBody): Promise<McpServer> {
    return requestJson<McpServer>(`/context-api/api/mcp-servers/${encodeURIComponent(name)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  deleteMcpServer(name: string): Promise<void> {
    return requestJson<void>(`/context-api/api/mcp-servers/${encodeURIComponent(name)}`, {
      method: 'DELETE',
    });
  },
  discoverMcpTools(name: string): Promise<DiscoveryResult> {
    return requestJson<DiscoveryResult>(`/context-api/api/mcp-servers/${encodeURIComponent(name)}/discover`, {
      method: 'POST',
    });
  },
  listTools(params?: { is_active?: boolean; server_id?: string }): Promise<ToolDef[]> {
    return requestJson<ToolDef[]>(`/context-api/api/tools${buildQuery(params ?? {})}`);
  },
  listStateFields(params?: { field_type?: FieldType; is_active?: boolean }): Promise<StateFieldDef[]> {
    return requestJson<StateFieldDef[]>(`/context-api/api/state-fields${buildQuery(params ?? {})}`);
  },
  createStateField(body: { name: string; field_type: FieldType; description?: string; constraints?: Record<string, unknown>; default_value?: unknown }): Promise<StateFieldDef> {
    return requestJson<StateFieldDef>('/context-api/api/state-fields', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  listProviders(): Promise<Provider[]> {
    return requestJson<Provider[]>('/context-api/providers');
  },
  upsertProvider(id: string, body: UpsertProviderRequest): Promise<Provider> {
    return requestJson<Provider>(`/context-api/providers/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  deleteProvider(id: string): Promise<void> {
    return requestJson<void>(`/context-api/providers/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    });
  },
  refreshProviderModels(id: string): Promise<Provider> {
    return requestJson<Provider>(`/context-api/providers/${encodeURIComponent(id)}/models/refresh`, {
      method: 'POST',
    });
  },
  getDefaultLoopTemplate(): Promise<DefaultLoopTemplate> {
    return requestJson<DefaultLoopTemplate>('/context-api/api/platform-settings/default-loop-template');
  },
  setDefaultLoopTemplate(name: string | null): Promise<DefaultLoopTemplate> {
    return requestJson<DefaultLoopTemplate>('/context-api/api/platform-settings/default-loop-template', {
      method: 'PUT',
      body: JSON.stringify({ name }),
    });
  },
  getHealth(): Promise<ServiceHealth> {
    return requestJson<ServiceHealth>('/context-api/health');
  },
};
