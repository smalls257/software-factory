import type { FiringSpec } from './triggerTypes';

export type TriggerFiringKind =
  | 'manual'
  | 'branch_merge'
  | 'github_issue'
  | 'jira_transition'
  | 'cron'
  | 'alert_webhook'
  | 'pull_request'
  | 'workflow_run';

export interface TriggerFiringMeta {
  kind: TriggerFiringKind;
  hasDetail: boolean;
  detailLabel: string;
  placeholder: string;
  defaultDetail: string;
  secondaryLabel?: string;
  secondaryPlaceholder?: string;
}

export interface TriggerFiringExtra {
  secondary?: string;
  action?: string | null;
  to_status?: string | null;
  timezone?: string | null;
  severity?: string | null;
  service?: string | null;
  label?: string | null;
  conclusion?: string | null;
  branch?: string | null;
}

export const TRIGGER_FIRING_META: Record<TriggerFiringKind, TriggerFiringMeta> = {
  manual: { kind: 'manual', hasDetail: false, detailLabel: '', placeholder: '', defaultDetail: '' },
  branch_merge: { kind: 'branch_merge', hasDetail: true, detailLabel: 'Target Branch', placeholder: 'main', defaultDetail: 'main' },
  github_issue: { kind: 'github_issue', hasDetail: true, detailLabel: 'Issue Label Filter', placeholder: 'bug', defaultDetail: '', secondaryLabel: 'Issue Action (optional)', secondaryPlaceholder: 'opened' },
  jira_transition: { kind: 'jira_transition', hasDetail: true, detailLabel: 'Jira Project Key', placeholder: 'PROJ', defaultDetail: 'PROJ', secondaryLabel: 'To Status (optional)', secondaryPlaceholder: 'In Progress' },
  cron: { kind: 'cron', hasDetail: true, detailLabel: 'Cron Schedule (UTC)', placeholder: '0 */6 * * *', defaultDetail: '0 * * * *', secondaryLabel: 'Timezone (optional)', secondaryPlaceholder: 'UTC' },
  alert_webhook: { kind: 'alert_webhook', hasDetail: true, detailLabel: 'Alert Source', placeholder: 'grafana', defaultDetail: '', secondaryLabel: 'Severity (optional)', secondaryPlaceholder: 'critical' },
  pull_request: { kind: 'pull_request', hasDetail: true, detailLabel: 'Base Branch', placeholder: 'main', defaultDetail: '', secondaryLabel: 'PR Action (optional)', secondaryPlaceholder: 'opened' },
  workflow_run: { kind: 'workflow_run', hasDetail: true, detailLabel: 'Workflow Name', placeholder: 'ci.yml', defaultDetail: '', secondaryLabel: 'Conclusion (optional)', secondaryPlaceholder: 'failure' },
};

export const TRIGGER_FIRING_KINDS: readonly TriggerFiringKind[] = Object.keys(
  TRIGGER_FIRING_META,
) as TriggerFiringKind[];

export function getTriggerFiringMeta(kind: TriggerFiringKind): TriggerFiringMeta {
  return TRIGGER_FIRING_META[kind];
}

const opt = (v?: string | null): string | null => {
  const trimmed = v?.trim();
  return trimmed ? trimmed : null;
};

const BUILDERS: Record<TriggerFiringKind, (value: string, extra?: TriggerFiringExtra) => FiringSpec> = {
  manual: () => ({ kind: 'manual' }),
  branch_merge: (value) => ({ kind: 'branch_merge', branch: value || 'main' }),
  github_issue: (value, extra) => ({ kind: 'github_issue', label: value || null, action: opt(extra?.action ?? extra?.secondary) }),
  jira_transition: (value, extra) => ({ kind: 'jira_transition', project_key: value || 'PROJ', to_status: opt(extra?.to_status ?? extra?.secondary) }),
  cron: (value, extra) => ({ kind: 'cron', schedule: value || '0 * * * *', timezone: opt(extra?.timezone ?? extra?.secondary) }),
  alert_webhook: (value, extra) => ({ kind: 'alert_webhook', source: value || null, severity: opt(extra?.severity ?? extra?.secondary), service: opt(extra?.service) }),
  pull_request: (value, extra) => ({ kind: 'pull_request', action: opt(extra?.action ?? extra?.secondary), base_branch: value || null, label: opt(extra?.label) }),
  workflow_run: (value, extra) => ({ kind: 'workflow_run', workflow: value || null, conclusion: opt(extra?.conclusion ?? extra?.secondary), branch: opt(extra?.branch) }),
};

/** Build a serialized FiringSpec matching FactoryOrchestrator.Core.Attachments.FiringSpec. */
export function buildTriggerFiring(kind: TriggerFiringKind, detail = '', extra?: TriggerFiringExtra): FiringSpec {
  return BUILDERS[kind](detail.trim(), extra);
}
