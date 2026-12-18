import type { AttentionItem, FactoryTask, Run, TriggerOverview } from '../../core/executionTypes';
import { describeAttention } from '../../core/attentionLabel';
import { describeOutcome } from '../../core/runOutcome';
import { buildIssueLink, cleanTaskTitle, firstLine, isUsableRunId, type IssueLink } from '../../core/sessionRowModel';
import { STARTER_LOOPS, starterLoopName } from '../../core/starterLibrary';
import { keepEachRunOnce } from './sessionDedupe';
import { toTriggerItems } from './triggerRows';

export type SessionGroupId = 'attention' | 'active' | 'failed' | 'observer' | 'completed';

export interface SessionRowItem {
  id: string; runId: string | null; attentionId: string | null;
  triggerFiring?: { triggerId: string; firingId: string } | null;
  group: SessionGroupId; title: string; repo: string; loopLabel: string;
  status: string; projectId: string | null; prUrl: string | null; issueRef: string | null;
  /** Raw detail text (engine codes, messages); shown only behind Details. */
  summary: string;
  /** Plain-English result sentence; the raw code stays in `summary`. */
  headline: string | null;
  issue: IssueLink | null; startedAt: string | null; endedAt: string | null;
}

function isObserverTask(task: FactoryTask | null | undefined): boolean {
  if (!task) return false;
  const loop = task.loopRef ?? '';
  return task.repo === 'observer/none' || loop.startsWith(starterLoopName(STARTER_LOOPS.watchHealth)) || loop.startsWith(starterLoopName(STARTER_LOOPS.triageTicket));
}

export function buildIssueRef(task: FactoryTask | null | undefined): string | null {
  if (!task) return null;
  if (task.jiraIssueKey) return task.jiraIssueKey;
  return task.githubIssueNumber ? `#${task.githubIssueNumber}` : null;
}

export function extractRunFailureSummary(run: Run): string | null {
  const fr = run.failureReason;
  const frDetail = fr && typeof fr === 'object'
    ? String(fr.error ?? fr.reason ?? fr.message ?? JSON.stringify(fr))
    : null;
  const primary = run.error || frDetail;
  if (primary && run.terminationReason) return `${run.terminationReason}: ${primary}`;
  return primary || run.terminationReason || null;
}

function classifyRunGroup(run: Run, task: FactoryTask | undefined, hasAttention: boolean): SessionGroupId {
  if (run.status === 'WaitingGate' || hasAttention) return 'attention';
  if (run.status === 'Failed' || run.status === 'Cancelled') return 'failed';
  if (run.status === 'Running' || run.status === 'Queued') return isObserverTask(task) ? 'observer' : 'active';
  return 'completed';
}

function runHeadline(run: Run, att: AttentionItem | undefined): string | null {
  if (att) return describeAttention(att.eventType, att.node);
  return describeOutcome(run.terminationReason ?? extractRunFailureSummary(run), run.cyclesCompleted)?.headline ?? null;
}

function toRunItem(run: Run, task: FactoryTask | undefined, att: AttentionItem | undefined): SessionRowItem {
  const status = run.status === 'WaitingGate' ? 'WaitingGate' : att ? 'Attention' : run.status;
  return {
    id: `run:${run.id}`, runId: run.id, attentionId: att?.id ?? null,
    group: classifyRunGroup(run, task, Boolean(att)),
    title: cleanTaskTitle(task?.title) || `Session ${run.id.slice(0, 8)}`,
    repo: task?.repo || 'observer/none', loopLabel: task?.loopRef || 'loop', status,
    projectId: task?.projectId ?? null, prUrl: run.prUrl ?? null, issueRef: buildIssueRef(task), issue: buildIssueLink(task),
    startedAt: run.startedAt, endedAt: run.completedAt ?? null, headline: runHeadline(run, att),
    summary: att?.message || extractRunFailureSummary(run) || (run.prUrl ? `PR opened: ${run.prUrl}` : `Attempt #${run.attempt}`),
  };
}

function partitionAttention(attention: AttentionItem[], runIds: Set<string>) {
  const byRun = new Map<string, AttentionItem>();
  const orphans: AttentionItem[] = [];
  for (const item of attention) {
    if (item.resolved) continue;
    if (item.runId && runIds.has(item.runId)) {
      if (!byRun.has(item.runId)) byRun.set(item.runId, item);
    } else {
      orphans.push(item);
    }
  }
  return { byRun, orphans };
}

function toOrphanAttentionRow(att: AttentionItem, task: FactoryTask | undefined): SessionRowItem {
  return {
    id: `att:${att.id}`, runId: isUsableRunId(att.runId) ? att.runId : null, attentionId: att.id, group: 'attention',
    title: cleanTaskTitle(task?.title) || firstLine(att.message) || att.eventType, repo: task?.repo || 'observer/none',
    loopLabel: task?.loopRef || att.node || 'observer', status: 'Attention',
    projectId: task?.projectId ?? null, prUrl: null, issueRef: buildIssueRef(task), issue: buildIssueLink(task),
    startedAt: att.createdAt, endedAt: null, headline: describeAttention(att.eventType, att.node),
    summary: att.message ? `${att.message}\n\n(${att.eventType} at ${att.node})` : `${att.eventType} at ${att.node}`,
  };
}

export function classifySessions(
  runs: Run[], tasks: FactoryTask[], attention: AttentionItem[], triggers: TriggerOverview[], projectFilter: string | null,
): SessionRowItem[] {
  const taskMap = new Map<string, FactoryTask>(tasks.map((t) => [t.id, t]));
  const { byRun, orphans } = partitionAttention(attention, new Set(runs.map((r) => r.id)));
  const runRows = runs.map((run) => toRunItem(run, run.task ?? taskMap.get(run.taskId), byRun.get(run.id)));
  const attRows = orphans.map((att) => toOrphanAttentionRow(att, taskMap.get(att.taskId)));
  const all = keepEachRunOnce([...runRows, ...attRows, ...toTriggerItems(triggers)]);
  return projectFilter ? all.filter((r) => r.projectId === projectFilter) : all;
}
