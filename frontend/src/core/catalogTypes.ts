export * from './registryTypes';

export type EdgeStyle = 'default' | 'retry' | 'feedback' | 'escalation';

export interface EdgeCondition {
  always?: boolean;
  field?: string;
  op?: string;
  value?: unknown;
  other_field?: string;
  and?: EdgeCondition[];
  or?: EdgeCondition[];
}

export interface LoopGraphNode {
  id?: string;
  ref?: string;
  label?: string;
  type?: string;
  params?: Record<string, unknown>;
  metadata?: Record<string, string>;
}

export interface LoopGraphEdge {
  source: string;
  target: string;
  condition?: EdgeCondition;
  style?: EdgeStyle | string;
}

export interface LoopPhaseGateConfig {
  type: string;
  params?: Record<string, unknown>;
}

export interface LoopPhase {
  id?: string;
  name: string;
  type?: string;
  order?: number;
  description?: string;
  environment?: string | null;
  lifecycles?: Array<string | { ref: string }>;
  gate_config?: LoopPhaseGateConfig | null;
  on_failure?: string | null;
  pending_reason?: string | null;
}

export interface LoopGraphSpec {
  entry_node?: string;
  entry?: string;
  nodes?: Array<string | LoopGraphNode>;
  edges?: Array<[string, string] | LoopGraphEdge>;
  phases?: LoopPhase[];
  execution_mode?: string | null;
}

export interface LoopParamSlot {
  name: string;
  type?: string;
  description?: string;
  default?: unknown;
  choices?: string[] | null;
  required?: boolean;
}

export interface LoopRepeatConfig {
  max_cycles?: number | string;
  until?: EdgeCondition | Record<string, unknown>;
  convergence_metric?: string;
  carry_outputs?: string[];
}

export interface Loop {
  id: string;
  namespace: string;
  name: string;
  description: string;
  is_active: boolean;
  /** Newest published version; null while the loop has none. */
  latest_version?: number | null;
  /** Every published version, newest first; numbers can skip, so never count down from latest. */
  published_versions?: number[];
  created_at?: string | null;
  updated_at?: string | null;
}

export interface LoopValidation {
  content_hash: string;
  node_count: number;
}

export interface LoopVersion {
  id: string;
  loop_id: string;
  namespace: string;
  name: string;
  version: number;
  graph: LoopGraphSpec | null;
  params: LoopParamSlot[] | Record<string, unknown> | null;
  outputs: string[] | null;
  repeat_config: LoopRepeatConfig | null;
  execution_mode?: string | null;
  content_hash: string;
  author?: string | null;
  created_at?: string | null;
}

export interface LoopDefinition {
  namespace?: string;
  name: string;
  description?: string;
  graph?: LoopGraphSpec | null;
  params?: LoopParamSlot[] | Record<string, unknown> | null;
  outputs?: string[] | null;
  repeat_config?: LoopRepeatConfig | null;
  execution_mode?: string | null;
  author?: string | null;
}

export interface PinClosureNode {
  ref: string;
  kind: 'agent' | 'action' | 'gate' | 'loop';
  name: string;
  version: number;
  config?: Record<string, unknown>;
  closure?: PinClosure;
}

export interface PinClosure {
  loop_version_id?: string;
  bound_params?: Record<string, unknown>;
  entry_node?: string;
  nodes: PinClosureNode[];
  edges: LoopGraphEdge[];
  repeat_config?: LoopRepeatConfig | null;
  outputs?: string[] | null;
}

export interface PinRecord {
  id: string;
  namespace: string;
  loop_version_id: string;
  loop?: { name: string; version: number } | null;
  loop_name?: string;
  loop_version?: number;
  bound_params: Record<string, unknown>;
  closure: PinClosure;
  content_hash: string;
  created_at?: string;
}

export interface CutPinRequest {
  loop: string;
  namespace?: string;
  params?: Record<string, unknown>;
}

export interface AgentDefinition {
  namespace: string;
  name: string;
  version: number;
  description: string;
  prompt: Record<string, unknown> | null;
  params: Array<Record<string, unknown>> | null;
  model_binding: Record<string, unknown> | null;
  skills: Record<string, unknown> | null;
  output_contract: Record<string, unknown> | null;
  execution_environment: Record<string, unknown> | null;
  derived_from: Record<string, unknown> | null;
  is_active: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface AgentScoringProfile {
  role: string;
  display_name: string;
  description: string;
  system_prompt: string;
  timeout_seconds: number;
  is_active: boolean;
  trigger_config: Record<string, boolean>;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface UpsertAgentProfileRequest {
  display_name: string;
  description: string;
  system_prompt: string;
  timeout_seconds: number;
  is_active: boolean;
  trigger_config: Record<string, boolean>;
}
