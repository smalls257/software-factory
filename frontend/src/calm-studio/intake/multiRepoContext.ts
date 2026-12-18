import type { Project } from '../../core/executionTypes';
import type { GitHubRepo } from '../../core/registrySourceTypes';

export function resolveMultiRepoContext(
  project: Project | null,
  selectedGitHubRepo: string | undefined,
  githubRepos: GitHubRepo[] | undefined,
): { activeRepo: string; repoChoices: string[] } {
  const projectRepos = project?.repos.map((r) => r.repo) ?? [];
  const stored = selectedGitHubRepo || '';
  const activeRepo = projectRepos.includes(stored) ? stored : (projectRepos[0] || stored);
  const ghSlugs = githubRepos?.map((r) => r.full_name) ?? [];
  const repoChoices = Array.from(new Set([...projectRepos, ...ghSlugs]));
  return { activeRepo, repoChoices };
}
