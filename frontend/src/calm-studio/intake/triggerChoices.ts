import type { TriggerFiringKind } from '../../core/triggerFiring';

/** GitHub webhook actions; offered as choices because the platform only matches these exact strings. */
export const ISSUE_ACTIONS = ['opened', 'edited', 'closed', 'reopened', 'labeled'] as const;
export const PR_ACTIONS = ['opened', 'synchronize', 'reopened', 'closed', 'ready_for_review', 'labeled'] as const;
export const RUN_CONCLUSIONS = ['success', 'failure', 'cancelled', 'timed_out'] as const;

export const FIRING_KIND_LABELS: Record<TriggerFiringKind, string> = {
  manual: 'Manually (Fire Now)',
  branch_merge: 'A branch is merged',
  github_issue: 'A GitHub issue changes',
  jira_transition: 'A Jira issue transitions',
  cron: 'On a schedule',
  alert_webhook: 'An alert arrives',
  pull_request: 'A pull request changes',
  workflow_run: 'A workflow run finishes',
};

export interface FieldChoices { detail?: readonly string[]; secondary?: readonly string[] }

export function choicesFor(kind: TriggerFiringKind, branches: string[], workflows: string[]): FieldChoices {
  switch (kind) {
    case 'branch_merge': return { detail: branches };
    case 'pull_request': return { detail: branches, secondary: PR_ACTIONS };
    case 'github_issue': return { secondary: ISSUE_ACTIONS };
    case 'workflow_run': return { detail: workflows, secondary: RUN_CONCLUSIONS };
    default: return {};
  }
}
