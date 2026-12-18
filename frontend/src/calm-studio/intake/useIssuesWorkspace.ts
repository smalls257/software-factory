import { useEffect, useState } from 'react';
import { issueRunPlacement } from '../../core/engineChoice';
import { latestLoopRef } from '../../core/loopDslGenerator';
import { STARTER_LOOPS } from '../../core/starterLibrary';
import { useFactory } from '../../state/useFactoryStore';
import { resolveMultiRepoContext } from './multiRepoContext';
import { ALL_REPOS } from './issueScope';
import { useAllRepoIssues, type RepoIssue } from './useAllRepoIssues';

/** Everything the issues tab needs from the store, so the tab itself only lays out UI. */
export function useIssuesWorkspace() {
  const { state, actions } = useFactory();
  const project = state.projects.find((p) => p.id === state.selection.projectId) || state.projects[0] || null;
  const { activeRepo, repoChoices } = resolveMultiRepoContext(project, state.hubSurface?.selectedGitHubRepo, state.hubSurface?.githubRepos);
  const projectRepos = project?.repos.map((r) => r.repo) ?? [];
  const [allRepos, setAllRepos] = useState(false);
  const aggregated = useAllRepoIssues(projectRepos, allRepos);
  const jiraKey = project?.jiraProjectKey ?? '';
  const hub = actions.hubActions;

  useEffect(() => {
    if (activeRepo && !allRepos) void hub?.refreshGitHubIssues(activeRepo, 'open');
    if (jiraKey && project) void hub?.refreshJiraIssues(project.id);
  }, [activeRepo, allRepos, project?.id, jiraKey]);

  const placement = issueRunPlacement(project?.defaultEngine, state.harness?.platformSettings, state.sandboxMode ?? 'Docker');
  const fallbackLoop = state.loops.map(latestLoopRef).find((ref) => ref !== null) ?? STARTER_LOOPS.buildFeature;
  const singleRepoRows: RepoIssue[] = (state.hubSurface?.githubIssues ?? []).map((issue) => ({ repo: activeRepo, issue }));

  return {
    activeRepo, repoChoices, projectRepos, allRepos, jiraKey,
    canCompose: Boolean(activeRepo) && !allRepos,
    ghRows: allRepos ? aggregated.rows : singleRepoRows,
    jiraIssues: state.hubSurface?.jiraIssues ?? [],
    failures: allRepos ? aggregated.failures : [],
    scopeLabel: allRepos ? 'this project' : (activeRepo || 'this project'),
    reload: () => (allRepos ? aggregated.reload() : void hub?.refreshGitHubIssues(activeRepo, 'open')),
    reloadJira: () => project && void hub?.refreshJiraIssues(project.id),
    changeScope: (value: string) => {
      setAllRepos(value === ALL_REPOS);
      if (value !== ALL_REPOS) void hub?.refreshGitHubIssues(value, 'open');
    },
    createIssue: async (title: string, body: string) => Boolean(await hub?.openGitHubIssue(activeRepo, { title, body })),
    startGitHub: (row: RepoIssue) => project && void hub?.runGitHubIssue(row.repo, row.issue.number, { project: project.name, loop: project.defaultLoopRef || fallbackLoop, ...placement, post_comment: true }),
    startJira: (key: string) => project && void actions.studioActions?.runJiraIssue(project.id, key, placement),
  };
}
