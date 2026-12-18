import type { Run, RunStatus } from './executionTypes';
import type { EngineSettings } from './engineChoice';
import type { SandboxMode } from './platformTypes';
import type { SecretReadinessSurface } from './secretReadiness';

export interface PagedRunsResponse { items: Run[]; total: number; page: number; limit: number; }

export interface RunsFilterParams {
  taskId?: string; status?: string; projectId?: string;
  loopRef?: string; search?: string; page?: number; limit?: number;
}

export interface PlatformRuntimeSettings extends EngineSettings {
  writebackEnabled: boolean;
  cloudRegion: string;
  oidcRoleArn: string;
  defaultSandboxMode: SandboxMode;
}

export type TerminalRuntimeMode = 'local_cli' | 'container';

// Read-only: the orchestrator's GitHub credential comes from its environment, not from Studio.
export interface GitHubAuthSettings {
  activeMode: string;
  hasEnvPat: boolean;
  hasAppCredentials: boolean;
}

export interface LocalRuntimeStatus {
  bridgeReachable: boolean;
  cliInstalled: boolean;
  version?: string | null;
  bridgeUrl: string;
  useLocalCliForChat: boolean;
}

export interface ProviderAuthStatus {
  provider_id: string;
  auth_mode: string;
  bridge_reachable: boolean;
  cli_installed: boolean;
  version?: string | null;
  codespaces_sso_ready?: boolean;
}

export interface OperationalDailyMetric {
  date: string; total: number; completed: number; failed: number; avgDurationSeconds: number;
}

export interface OperationalMetrics {
  totalRunsToday: number;
  totalRunsLast7Days: number;
  successRateLast7Days: number;
  avgDurationSecondsLast7Days: number;
  retryCountLast7Days: number;
  queueDepth: number;
  activeRuns: number;
  dailyBreakdown: OperationalDailyMetric[];
}

/** One loop agent/step, counted from run step records. Unknown origin is never folded into manual. */
export interface AgentStepAnalytics {
  agentName: string;
  totalInvocations: number;
  autonomousInvocations: number;
  manualInvocations: number;
  unknownInvocations: number;
  stepsCompleted: number;
  stepsFailed: number;
}

export interface AgentAnalyticsResponse {
  days: number;
  agents: AgentStepAnalytics[];
  runs: Array<{ status: string; count: number }>;
}

export interface QualitySnapshot {
  id: string; runId: string; taskId: string; projectId?: string | null; repo: string;
  overallScore: number; avgComplexity: number; maxComplexity: number; maintainabilityIndex: number;
  totalViolations: number; violations: string; filesAnalyzed: number; createdAt: string;
}

export interface MemoryRecord {
  id: string; content: string; memory_type: string; scope: string;
  confidence: number; score: number; source?: string; signals?: Record<string, unknown>;
}

export interface CreateMemoryInput {
  content: string;
  memory_type: string;
  scope: string;
  scope_id: string;
  confidence?: number;
}

export interface MemorySearchInput {
  query: string;
  scope_id?: string | null;
  memory_type?: string | null;
  k?: number;
  min_confidence?: number;
}

export interface CompileContextInput {
  agent_role: string;
  task: { id: string; title: string; description?: string; repo?: string; directory_scope?: string | null };
  project_id?: string | null;
  token_budget?: number;
  include_graph?: boolean;
}

export interface CompiledContextPreview {
  context_id: string;
  compiled_payload: {
    memories: MemoryRecord[];
    entities: unknown[];
    project_state: Record<string, unknown>;
    conversation_summary?: string | null;
  };
  metadata: {
    tokens_used: number;
    tokens_budget: number;
    memories_included: number;
    memories_excluded: number;
    compilation_time_ms: number;
    tokens_by_section: Record<string, number>;
    scoring_weights_used: Record<string, number>;
  };
}

export interface AgentsMdDocument { repo: string; path: string; content: string; sha: string | null; }
export interface GitHubTreeEntry { path: string; type: 'blob' | 'tree' | string; }
export interface HelperChatResponse {
  reply?: string; response?: string; message?: string; conversationId?: string;
  assistantMessage?: { content?: string | null } | null;
  [key: string]: unknown;
}

export interface HarnessSurfaceState {
  platformSettings: PlatformRuntimeSettings | null;
  localRuntime?: LocalRuntimeStatus | null;
  githubAuth?: GitHubAuthSettings | null;
  secretReadiness?: SecretReadinessSurface | null;
  providerAuth?: Record<string, ProviderAuthStatus>;
  operationalMetrics: OperationalMetrics | null;
  agentAnalytics: AgentAnalyticsResponse | null;
  qualitySnapshots: QualitySnapshot[];
  memories: MemoryRecord[];
  compiledContextPreview: CompiledContextPreview | null;
  agentsMdDoc: AgentsMdDocument | null;
  repoTreePaths: string[];
}

export function createInitialHarnessSurfaceState(): HarnessSurfaceState {
  return {
    platformSettings: null, localRuntime: null, githubAuth: null, secretReadiness: null, providerAuth: {},
    operationalMetrics: null, agentAnalytics: null,
    qualitySnapshots: [], memories: [], compiledContextPreview: null,
    agentsMdDoc: null, repoTreePaths: [],
  };
}

const WIRE_RUN_STATUS_MAP: Record<string, RunStatus> = {
  'run.started': 'Running', running: 'Running', Running: 'Running',
  'run.completed': 'Completed', completed: 'Completed', Completed: 'Completed',
  'run.failed': 'Failed', failed: 'Failed', Failed: 'Failed',
  'run.gate_waiting': 'WaitingGate', waiting_gate: 'WaitingGate', gate_waiting: 'WaitingGate', WaitingGate: 'WaitingGate',
  'run.queued': 'Queued', queued: 'Queued', Queued: 'Queued',
  'run.cancelled': 'Cancelled', cancelled: 'Cancelled', Cancelled: 'Cancelled',
};

export function normalizeWireRunStatus(raw: string): RunStatus | null {
  return WIRE_RUN_STATUS_MAP[raw?.trim()] ?? null;
}
