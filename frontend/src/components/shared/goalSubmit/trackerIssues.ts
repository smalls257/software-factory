import type { JiraIssueSummary } from '../../../core/cicdTypes';
import type { GitHubIssue } from '../../../core/registrySourceTypes';

// One shape for both trackers so the picker, the description prefill and the run request
// never branch on which tracker an issue came from.
export interface TrackerIssue {
  id: string;
  label: string;
  title: string;
  body: string;
  url?: string;
  githubIssueNumber?: number;
  jiraIssueKey?: string;
}

export function fromGitHubIssue(issue: GitHubIssue): TrackerIssue {
  return {
    id: `gh-${issue.number}`, label: `#${issue.number} ${issue.title}`,
    title: issue.title, body: issue.body ?? '', url: issue.html_url, githubIssueNumber: issue.number,
  };
}

// Jira summaries carry no body; the description starts from the summary alone.
export function fromJiraIssue(issue: JiraIssueSummary): TrackerIssue {
  return {
    id: `jira-${issue.key}`, label: `${issue.key} ${issue.summary}`,
    title: issue.summary, body: '', url: issue.url ?? undefined, jiraIssueKey: issue.key,
  };
}

export function issueTaskText(issue: TrackerIssue): string {
  const body = issue.body.trim();
  return body ? `${issue.title}\n\n${body}` : issue.title;
}

export function issueRunLinks(issue: TrackerIssue | null): { github_issue_number?: number; jira_issue_key?: string } {
  if (!issue) return {};
  if (issue.githubIssueNumber !== undefined) return { github_issue_number: issue.githubIssueNumber };
  return issue.jiraIssueKey ? { jira_issue_key: issue.jiraIssueKey } : {};
}
