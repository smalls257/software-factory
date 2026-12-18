export type TriggerState = 'active' | 'paused';
export type TriggerApproval = 'none' | 'before_start';
export type TriggerConcurrency = 'serialize' | 'allow_parallel';

/** Wire shape of the server's polymorphic binding: a literal is `{kind: 'value'}`, an event field `{kind: 'from_event'}`. */
export type TriggerBinding = { kind: 'value'; value: unknown } | { kind: 'from_event'; field: string };

export interface FiringSpec {
  kind: string;
  branch?: string | null;
  project_key?: string;
  to_status?: string | null;
  label?: string | null;
  action?: string | null;
  schedule?: string;
  timezone?: string | null;
  source?: string | null;
  severity?: string | null;
  service?: string | null;
  base_branch?: string | null;
  workflow?: string | null;
  conclusion?: string | null;
  cron?: string;
  event?: string;
  filter?: Record<string, unknown>;
}

export interface Trigger {
  id: string;
  project_id: string;
  name: string;
  loop_ref: string;
  repo: string;
  bindings: Record<string, TriggerBinding>;
  firing: FiringSpec;
  state: TriggerState | string;
  approval: TriggerApproval | string;
  concurrency: TriggerConcurrency | string;
}

export interface TriggerFiring {
  id: string;
  received_at: string;
  source: string;
  event_payload: Record<string, string>;
  outcome: string;
  outcome_detail?: string | null;
  superseded_by?: string | null;
  run_id?: string | null;
  decided_at?: string | null;
}

export interface TriggerOverview {
  trigger: Trigger;
  last_firing?: TriggerFiring | null;
  last_event_received?: string | null;
  update_available?: boolean | null;
  latest_version?: number | null;
}

export type TriggerBindings = Record<string, TriggerBinding>;

export interface TriggerDraftBody {
  name: string;
  loop_ref: string;
  repo: string;
  bindings?: Record<string, TriggerBinding>;
  firing: FiringSpec;
  approval: TriggerApproval;
  concurrency: TriggerConcurrency;
}

export interface AttentionItem {
  id: string;
  runId: string;
  taskId: string;
  node: string;
  eventType: string;
  message: string;
  metadata?: string | null;
  resolved: boolean;
  resolvedAt?: string | null;
  resolvedBy?: string | null;
  createdAt: string;
}
