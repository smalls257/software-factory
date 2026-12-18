import type { JiraIssueSummary } from './cicdTypes';

export type CalmWorkspaceId = 'sessions' | 'studio' | 'intake' | 'registry' | 'settings';
export type StudioSubTabId = 'loops' | 'agents' | 'nodes';
export type LoopViewMode = 'visual' | 'sdk' | 'json';
export type CalmTheme = 'light' | 'dark';
export type JiraIntakeMode = 'manual_queue' | 'auto_run';

export interface CalmWorkspaceMeta {
  id: CalmWorkspaceId;
  label: string;
  shortLabel: string;
  path: string;
  description: string;
}

export const CALM_WORKSPACE_METAS: readonly CalmWorkspaceMeta[] = [
  {
    id: 'sessions',
    label: 'Sessions',
    shortLabel: 'Sessions',
    path: '/sessions',
    description: 'Prioritized by what needs your decision — healthy runs stay quiet',
  },
  {
    id: 'studio',
    label: 'Studio',
    shortLabel: 'Studio',
    path: '/studio',
    description: 'Design the delivery pipeline: stages, agents and the tools they use',
  },
  {
    id: 'intake',
    label: 'Project & Intake',
    shortLabel: 'Project & Intake',
    path: '/intake',
    description: 'Inherit org workflows, override slots, and filter down to exact Jira sub-tasks',
  },
  {
    id: 'registry',
    label: 'Org Registry',
    shortLabel: 'Org Registry',
    path: '/registry',
    description: 'Defined once in Git — shared across every project automatically',
  },
  {
    id: 'settings',
    label: 'Settings',
    shortLabel: 'Settings',
    path: '/settings',
    description: 'Integrations, model providers, local CLI bridge, observability & cloud defaults',
  },
];

export interface JiraIntakeFilter {
  issueTypes: string[];
  statuses: string[];
  includeLabels: string[];
  excludeLabels: string[];
  parentEpic?: string | null;
  intakeMode: JiraIntakeMode;
}

export function createEmptyJiraIntakeFilter(): JiraIntakeFilter {
  return {
    issueTypes: [],
    statuses: [],
    includeLabels: [],
    excludeLabels: [],
    parentEpic: null,
    intakeMode: 'manual_queue',
  };
}

function quoteJql(raw: string): string {
  const sanitized = raw
    .replace(/\\/g, '\\\\')
    .replace(/"/g, '\\"')
    .replace(/[\r\n]/g, ' ');
  return `"${sanitized}"`;
}

function formatInClause(field: string, op: 'in' | 'not in', values?: string[]): string | null {
  const cleaned = Array.from(
    new Set((values ?? []).map((v) => v.trim()).filter((v) => v.length > 0)),
  );
  if (cleaned.length === 0) return null;
  return `${field} ${op} (${cleaned.map(quoteJql).join(', ')})`;
}

export function buildJqlPreview(
  projectKey: string | null | undefined,
  filter?: JiraIntakeFilter | null,
): string {
  const key = (projectKey ?? '').trim();
  if (!key) return 'Configure a Jira Project Key to compute JQL.';
  const clauses: string[] = [`project = ${quoteJql(key)}`];
  if (filter) {
    const types = formatInClause('issuetype', 'in', filter.issueTypes);
    if (types) clauses.push(types);
    const statuses = formatInClause('status', 'in', filter.statuses);
    if (statuses) clauses.push(statuses);
    const epic = (filter.parentEpic ?? '').trim();
    if (epic) clauses.push(`parent = ${quoteJql(epic)}`);
    const inc = formatInClause('labels', 'in', filter.includeLabels);
    if (inc) clauses.push(inc);
    const exc = formatInClause('labels', 'not in', filter.excludeLabels);
    if (exc) clauses.push(exc);
  }
  return `${clauses.join(' AND ')} ORDER BY created DESC`;
}

export interface FilteredJiraIssuesResponse {
  jql: string;
  issues: JiraIssueSummary[];
}

export interface RunJiraIssueRequest {
  loop?: string | null;
  repo?: string | null;
  params?: Record<string, unknown> | null;
  sandbox_mode?: string | null;
  engine?: string | null;
  post_comment?: boolean;
}

export interface RunJiraIssueResponse {
  run_id: string;
  task_id: string;
  dashboard_url: string;
  jira_issue_key: string;
}

export interface UpdateProjectConfigRequest {
  defaultLoopRef?: string | null;
  defaultEngine?: string | null;
  slotOverrides?: Record<string, unknown>;
  intakeFilter?: JiraIntakeFilter;
  jiraProjectKey?: string | null;
}

export interface CreateArtifactPrRequest {
  path: string;
  content: string;
  commitMessage?: string;
  prTitle?: string;
  prBody?: string;
  branchPrefix?: string;
  sha?: string | null;
}

export interface CreateArtifactPrResponse {
  prUrl: string;
  branch: string;
  path: string;
}

export interface LoopBreadcrumbEntry {
  loopName: string;
  loopVersion: number | null;
  stageTitle: string;
}
