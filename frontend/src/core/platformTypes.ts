export type SandboxMode = 'Docker' | 'Codespaces' | 'Local';

export interface ConversationMessage {
  id: string;
  conversationId: string;
  role: 'user' | 'assistant' | string;
  content: string;
  metadata?: string | null;
  rawOutput?: string | null;
  createdAt: string;
}

export interface Conversation {
  id: string;
  projectId?: string | null;
  agentRole: string;
  metadata?: string | null;
  createdAt: string;
  messages: ConversationMessage[];
}

export interface AgentContainerInfo {
  id: string;
  name: string;
  role: string;
  status: string;
  runningFor: string;
  createdAt?: string | null;
  rawCreatedAt: string;
}

export interface AgentContainerSettings {
  max_concurrent_agent_containers: number;
}

export interface ProviderModelEntry {
  id: string;
  context_window?: number | null;
}

export interface Provider {
  id: string;
  display_name: string;
  agent_provider: string;
  base_url?: string | null;
  env_vars: Record<string, string>;
  // Derived by the service from the `secret://` values in env_vars; the value itself lives on the worker.
  secret_refs?: { env_key: string; name: string }[];
  available_models: ProviderModelEntry[];
  is_default: boolean;
  is_active: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface UpsertProviderRequest {
  display_name: string;
  agent_provider: string;
  base_url?: string | null;
  env_vars?: Record<string, string>;
  available_models?: ProviderModelEntry[];
  is_default?: boolean;
  is_active?: boolean;
}

export interface DefaultLoopTemplate {
  name: string | null;
}

export interface ServiceHealth {
  status: string;
  service?: string;
  checks?: Record<string, string>;
}

export interface ApiErrorPayload {
  status: number;
  endpoint: string;
  detail: string;
  occurredAt: string;
}

export type HubConnectionStatus =
  | 'connected'
  | 'reconnecting'
  | 'disconnected'
  | 'error';

export interface HubTelemetry {
  runs: HubConnectionStatus;
  projects: HubConnectionStatus;
  lastEventAt?: string | null;
  lastError?: string | null;
}
