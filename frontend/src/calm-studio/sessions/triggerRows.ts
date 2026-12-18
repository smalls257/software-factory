import type { TriggerOverview } from '../../core/executionTypes';
import type { SessionRowItem } from './sessionClassifier';

function toAwaitingApprovalTriggerRow(ov: TriggerOverview): SessionRowItem | null {
  const firing = ov.last_firing;
  if (firing?.outcome !== 'awaiting_approval') return null;
  return {
    id: `firing:${ov.trigger.id}:${firing.id}`, runId: firing.run_id ?? null, attentionId: null,
    triggerFiring: { triggerId: ov.trigger.id, firingId: firing.id }, group: 'attention',
    title: `Trigger approval: ${ov.trigger.name}`, repo: ov.trigger.repo || 'observer/none',
    loopLabel: ov.trigger.loop_ref, status: 'awaiting_approval', projectId: ov.trigger.project_id,
    prUrl: null, issueRef: firing.source || ov.trigger.firing.kind, issue: null, startedAt: firing.received_at ?? null, endedAt: null, headline: null,
    summary: firing.outcome_detail || `Awaiting start approval (${firing.source})`,
  };
}

function formatObserverFiringSummary(firing: TriggerOverview['last_firing']): string {
  if (!firing) return 'Scheduled observer active';
  const detail = firing.outcome_detail ? ` (${firing.outcome_detail})` : '';
  return `Last check: ${firing.outcome ?? ''}${detail}`;
}

function toActiveObserverTriggerRow(ov: TriggerOverview): SessionRowItem | null {
  const kind = ov.trigger.firing.kind;
  if (ov.trigger.state !== 'active' || (kind !== 'cron' && kind !== 'alert_webhook')) return null;
  const firing = ov.last_firing;
  const outcome = firing?.outcome ?? '';
  return {
    id: `trig:${ov.trigger.id}`, runId: firing?.run_id ?? null, attentionId: null, group: 'observer',
    title: `Read-only observer: ${ov.trigger.name}`, repo: ov.trigger.repo || 'observer/none',
    loopLabel: ov.trigger.loop_ref, status: /fail|error/i.test(outcome) ? outcome : 'Healthy',
    projectId: ov.trigger.project_id, prUrl: null, issueRef: ov.trigger.firing.schedule || kind, issue: null, startedAt: firing?.received_at ?? null, endedAt: null, headline: null,
    summary: formatObserverFiringSummary(firing),
  };
}

export function toTriggerItems(triggers: TriggerOverview[]): SessionRowItem[] {
  return triggers.map((ov) => toAwaitingApprovalTriggerRow(ov) ?? toActiveObserverTriggerRow(ov)).filter((row): row is SessionRowItem => row !== null);
}
