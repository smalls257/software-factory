import type {
  AgentDefinition, AgentScoringProfile, CatalogNode,
  FieldType, Loop, LoopDefinition, LoopVersion, McpServer, McpTransport, NodeType,
  PinRecord, StateFieldDef, ToolDef, UpsertAgentProfileRequest,
} from '../core/catalogTypes';
import type {
  AttentionItem, CreateProjectRequest, FactoryTask, PrSummary, Project,
  Run, RunCycle, RunOutputChunk, RunStep, RunTreeNode, SubmitRunRequest, SubmitRunResponse,
  TriggerBindings, TriggerDraftBody, TriggerFiring, TriggerOverview,
} from '../core/executionTypes';
import type { HarnessSurfaceState, RunsFilterParams } from '../core/harnessTypes';
import type {
  AgentContainerInfo, AgentContainerSettings, ApiErrorPayload,
  HubTelemetry, Provider, SandboxMode,
  ServiceHealth, UpsertProviderRequest,
} from '../core/platformTypes';
import type { HubSurfaceState } from '../core/registrySourceTypes';
import type { SelectionState, ShellId } from '../core/shellTypes';
import type { HarnessActions } from './storeHarnessActions';
import type { RegistryHubActions } from './storeRegistryActions';
import type { StudioActions, StudioSurfaceState } from './storeStudioActions';

export type ResourceKey =
  | 'projects' | 'runs' | 'tasks' | 'runDetail' | 'triggers' | 'attention'
  | 'loops' | 'loopVersion' | 'pins' | 'agentDefinitions' | 'agentProfiles'
  | 'catalogNodes' | 'mcpServers' | 'tools' | 'stateFields' | 'providers'
  | 'agentContainers' | 'settings' | 'health'
  | 'sources' | 'skills' | 'prompts' | 'plugins' | 'observability' | 'github'
  | 'analytics' | 'memories' | 'context' | 'helper';

export interface ToastMessage {
  id: string;
  tone: 'info' | 'success' | 'error';
  message: string;
}

export interface FactoryState {
  activeShell: ShellId;
  selection: SelectionState;
  projects: Project[];
  runs: Run[];
  runsTotal?: number;
  runsPage?: number;
  runsQuery?: RunsFilterParams;
  tasks: FactoryTask[];
  selectedRun: Run | null;
  selectedRunSteps: RunStep[];
  selectedRunCycles: RunCycle[];
  selectedRunTree: RunTreeNode | null;
  selectedRunPrSummary: PrSummary | null;
  selectedRunOutput: RunOutputChunk[];
  selectedRunOutputTotal: number | null;
  triggers: TriggerOverview[];
  triggerFirings: Record<string, TriggerFiring[]>;
  attention: AttentionItem[];
  loops: Loop[];
  selectedLoopVersion: LoopVersion | null;
  selectedPin: PinRecord | null;
  agentDefinitions: AgentDefinition[];
  agentProfiles: AgentScoringProfile[];
  catalogNodes: CatalogNode[];
  mcpServers: McpServer[];
  tools: ToolDef[];
  stateFields: StateFieldDef[];
  providers: Provider[];
  agentContainers: AgentContainerInfo[];
  containerSettings: AgentContainerSettings | null;
  sandboxMode: SandboxMode;
  defaultLoopTemplate: string | null;
  orchestratorHealth: ServiceHealth | null;
  contextHealth: ServiceHealth | null;
  hubTelemetry: HubTelemetry;
  loading: Partial<Record<ResourceKey, boolean>>;
  errors: Partial<Record<ResourceKey, ApiErrorPayload>>;
  toasts: ToastMessage[];
  commandPaletteOpen: boolean;
  goalModalOpen: boolean;
  hubSurface?: HubSurfaceState;
  studioSurface?: StudioSurfaceState;
  harness?: HarnessSurfaceState;
}

export interface FactoryActions {
  switchShell(shellId: ShellId): void;
  updateSelection(patch: Partial<SelectionState>): void;
  setCommandPaletteOpen(open: boolean): void;
  setGoalModalOpen(open: boolean): void;
  dismissToast(id: string): void;
  clearError(resource: ResourceKey): void;
  refreshLoopDetail(name: string, version?: number): Promise<void>;
  createProject(body: CreateProjectRequest): Promise<Project | null>;
  submitRun(body: SubmitRunRequest): Promise<SubmitRunResponse | null>;
  approveGate(runId: string, comment?: string): Promise<boolean>;
  rejectGate(runId: string, comment?: string): Promise<boolean>;
  cancelRun(runId: string): Promise<boolean>;
  releaseKeptSandbox(runId: string): Promise<boolean>;
  loadMoreRunOutput(runId: string, loadedSoFar: RunOutputChunk[]): Promise<void>;
  rewindRun(runId: string, stepId: string, startNode: string): Promise<string | null>;
  resolveAttention(id: string): Promise<boolean>;
  createTrigger(projectId: string, body: TriggerDraftBody): Promise<boolean>;
  loadProjectTriggers(projectId: string): Promise<boolean>;
  updateTriggerBindings(id: string, bindings: TriggerBindings): Promise<boolean>;
  pauseTrigger(id: string): Promise<boolean>;
  resumeTrigger(id: string): Promise<boolean>;
  fireTrigger(id: string, eventFields?: Record<string, string>): Promise<boolean>;
  loadTriggerFirings(id: string): Promise<void>;
  approveTriggerFiring(triggerId: string, firingId: string): Promise<boolean>;
  rejectTriggerFiring(triggerId: string, firingId: string): Promise<boolean>;
  deleteTrigger(id: string): Promise<boolean>;
  publishLoop(body: LoopDefinition): Promise<LoopVersion | null>;
  loadPin(pinId: string): Promise<PinRecord | null>;
  upsertAgentProfile(role: string, body: UpsertAgentProfileRequest): Promise<boolean>;
  createCatalogNode(body: Partial<CatalogNode> & { name: string; node_type: NodeType }): Promise<boolean>;
  updateCatalogNode(name: string, body: Partial<CatalogNode> & { change_summary?: string }): Promise<boolean>;
  createStateField(body: { name: string; field_type: FieldType; description?: string }): Promise<boolean>;
  createMcpServer(body: { name: string; transport: McpTransport; description?: string; command?: string | null; url?: string | null }): Promise<boolean>;
  deleteMcpServer(name: string): Promise<boolean>;
  upsertProvider(id: string, body: UpsertProviderRequest): Promise<boolean>;
  deleteProvider(id: string): Promise<boolean>;
  refreshProviderModels(id: string): Promise<Provider | null>;
  setDefaultLoopTemplate(name: string | null): Promise<boolean>;
  killAgentContainer(name: string): Promise<boolean>;
  updateContainerCap(maxConcurrent: number): Promise<boolean>;
  switchSandboxMode(mode: SandboxMode): void;
  hubActions?: RegistryHubActions;
  studioActions?: StudioActions;
  harnessActions?: HarnessActions;
}

export interface FactoryContextValue {
  state: FactoryState;
  actions: FactoryActions;
}
