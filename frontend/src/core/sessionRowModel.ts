import type { FactoryTask } from './executionTypes';

export interface IssueLink { label: string; url: string | null }

const EMPTY_GUID = /^0{8}-0{4}-0{4}-0{4}-0{12}$/;

/** An all-zero id is how an unlinked run reaches the UI; requesting it only produces a 404. */
export function isUsableRunId(runId: string | null | undefined): runId is string {
  return Boolean(runId) && !EMPTY_GUID.test(runId as string);
}

function githubIssueLink(task: FactoryTask, issueNumber: number): IssueLink {
  const base = task.repoUrl?.replace(/\.git$/, '') || `https://github.com/${task.repo}`;
  return { label: `${task.repo}#${issueNumber}`, url: `${base}/issues/${issueNumber}` };
}

export function buildIssueLink(task: FactoryTask | null | undefined): IssueLink | null {
  if (!task) return null;
  if (task.githubIssueNumber) return githubIssueLink(task, task.githubIssueNumber);
  return task.jiraIssueKey ? { label: task.jiraIssueKey, url: null } : null;
}

export function firstLine(text: string, maxLength = 90): string {
  const line = text.trim().split('\n')[0].trim();
  return line.length > maxLength ? `${line.slice(0, maxLength - 1)}…` : line;
}

export function formatAge(startedAt: string | null | undefined, now: number = Date.now()): string {
  const started = startedAt ? Date.parse(startedAt) : NaN;
  if (Number.isNaN(started)) return '';
  const minutes = Math.max(0, Math.floor((now - started) / 60_000));
  if (minutes < 60) return `${minutes}m ago`;
  return minutes < 1440 ? `${Math.floor(minutes / 60)}h ago` : `${Math.floor(minutes / 1440)}d ago`;
}

/** Local-time absolute timestamp, shown as the tooltip behind the relative age. */
export function formatAbsolute(startedAt: string | null | undefined): string {
  const started = startedAt ? Date.parse(startedAt) : NaN;
  return Number.isNaN(started) ? '' : new Date(started).toLocaleString();
}

export function formatDuration(startedAt: string | null | undefined, endedAt: string | null | undefined): string {
  const start = startedAt ? Date.parse(startedAt) : NaN;
  const end = endedAt ? Date.parse(endedAt) : NaN;
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return '';
  const seconds = Math.round((end - start) / 1000);
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? `${minutes}m ${seconds % 60}s` : `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

/** Eight characters tell same-titled runs apart without printing a full GUID. */
export function shortRunId(runId: string | null | undefined): string {
  return isUsableRunId(runId) ? runId.slice(0, 8) : '';
}

/**
 * Older tasks stored the first 80 characters of "#N: title\n\nbody" as their title. The title
 * is only the first line; anything past it is body text and belongs in details.
 */
export function cleanTaskTitle(title: string | null | undefined, maxLength = 80): string {
  const firstLine = (title ?? '').split('\n').map((l) => l.trim()).find(Boolean) ?? '';
  const withoutIssuePrefix = firstLine.replace(/^#\d+:\s*/, '');
  if (withoutIssuePrefix.length <= maxLength) return withoutIssuePrefix;
  return `${withoutIssuePrefix.slice(0, maxLength - 1).replace(/\s+\S*$/, '')}…`;
}
