import { useState } from 'react';
import type { Project } from '../../../core/executionTypes';
import type { HubSurfaceState } from '../../../core/registrySourceTypes';
import { fromGitHubIssue, fromJiraIssue, issueTaskText, type TrackerIssue } from './trackerIssues';

// GitHub issues belong to the hub's currently loaded repo; listing them for any other repo
// would offer issues the run's repo does not have. Jira appears only when the project has a key.
export function listCandidateIssues(hub: HubSurfaceState | undefined, repo: string, project: Project | null): TrackerIssue[] {
  const github = hub?.selectedGitHubRepo === repo ? (hub.githubIssues ?? []).map(fromGitHubIssue) : [];
  const jira = project?.jiraProjectKey ? (hub?.jiraIssues ?? []).map(fromJiraIssue) : [];
  return [...github, ...jira];
}

export function useIssueSelection(
  hub: HubSurfaceState | undefined, repo: string, project: Project | null, setTaskText: (text: string) => void,
) {
  const [selectedIssue, setSelectedIssue] = useState<TrackerIssue | null>(null);

  const selectIssue = (issue: TrackerIssue | null) => {
    setSelectedIssue(issue);
    if (issue) setTaskText(issueTaskText(issue));
  };

  return {
    issues: listCandidateIssues(hub, repo, project), selectedIssue, selectIssue,
    clearIssue: () => setSelectedIssue(null),
  };
}
