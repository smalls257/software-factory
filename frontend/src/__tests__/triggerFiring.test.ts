import { describe, expect, it } from 'vitest';
import { buildTriggerFiring, getTriggerFiringMeta, TRIGGER_FIRING_KINDS } from '../core/triggerFiring';

describe('buildTriggerFiring', () => {
  it('exposes all 8 Orchestrator FiringSpec trigger kinds', () => {
    expect(TRIGGER_FIRING_KINDS).toEqual([
      'manual',
      'branch_merge',
      'github_issue',
      'jira_transition',
      'cron',
      'alert_webhook',
      'pull_request',
      'workflow_run',
    ]);
  });

  it('builds discriminated payloads matching Orchestrator FiringSpec variants', () => {
    expect(buildTriggerFiring('manual')).toEqual({ kind: 'manual' });
    expect(buildTriggerFiring('branch_merge', 'release')).toEqual({ kind: 'branch_merge', branch: 'release' });
    expect(buildTriggerFiring('branch_merge', '')).toEqual({ kind: 'branch_merge', branch: 'main' });
    expect(buildTriggerFiring('github_issue', 'bug')).toEqual({ kind: 'github_issue', label: 'bug', action: null });
    expect(buildTriggerFiring('github_issue', '')).toEqual({ kind: 'github_issue', label: null, action: null });
    expect(buildTriggerFiring('jira_transition', 'ENG')).toEqual({ kind: 'jira_transition', project_key: 'ENG', to_status: null });
    expect(buildTriggerFiring('cron', '*/15 * * * *', { secondary: 'America/New_York' })).toEqual({
      kind: 'cron',
      schedule: '*/15 * * * *',
      timezone: 'America/New_York',
    });
    expect(buildTriggerFiring('cron', '')).toEqual({ kind: 'cron', schedule: '0 * * * *', timezone: null });
    expect(buildTriggerFiring('alert_webhook', 'grafana', { secondary: 'critical', service: 'api' })).toEqual({
      kind: 'alert_webhook',
      source: 'grafana',
      severity: 'critical',
      service: 'api',
    });
    expect(buildTriggerFiring('pull_request', 'main', { secondary: 'opened', label: 'ci' })).toEqual({
      kind: 'pull_request',
      action: 'opened',
      base_branch: 'main',
      label: 'ci',
    });
    expect(buildTriggerFiring('workflow_run', 'aws-cicd-gated.yml', { secondary: 'failure', branch: 'main' })).toEqual({
      kind: 'workflow_run',
      workflow: 'aws-cicd-gated.yml',
      conclusion: 'failure',
      branch: 'main',
    });
  });

  it('provides field metadata for every firing kind', () => {
    expect(getTriggerFiringMeta('manual').hasDetail).toBe(false);
    expect(getTriggerFiringMeta('cron').detailLabel).toBe('Cron Schedule (UTC)');
    expect(getTriggerFiringMeta('workflow_run').detailLabel).toBe('Workflow Name');
  });
});
