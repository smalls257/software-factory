import { useEffect } from 'react';
import type { Project } from '../../../core/executionTypes';
import { useFactory } from '../../../state/useFactoryStore';

// Only repos the factory already knows are queried; refreshing on every keystroke of a
// half-typed slug would spray 404s at the GitHub endpoint.
export function useTrackerIssueRefresh(open: boolean, repo: string, knownRepos: string[], project: Project | null): void {
  const { actions } = useFactory();
  const repoIsKnown = knownRepos.includes(repo);
  useEffect(() => {
    if (open && repoIsKnown) void actions.hubActions?.refreshGitHubIssues(repo, 'open');
  }, [open, repo, repoIsKnown]);
  useEffect(() => {
    if (open && project?.jiraProjectKey) void actions.hubActions?.refreshJiraIssues(project.id);
  }, [open, project?.id, project?.jiraProjectKey]);
}
