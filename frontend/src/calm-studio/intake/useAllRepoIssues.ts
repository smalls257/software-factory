import { useCallback, useEffect, useState } from 'react';
import { githubApi } from '../../api/githubApi';
import type { GitHubIssue } from '../../core/registrySourceTypes';

export interface RepoIssue { repo: string; issue: GitHubIssue }
export interface RepoFailure { repo: string; error: string }

export interface AllRepoIssues {
  rows: RepoIssue[];
  failures: RepoFailure[];
  reload: () => void;
}

const reasonOf = (reason: unknown) => (reason instanceof Error ? reason.message : String(reason));

async function loadAcross(repos: string[]): Promise<{ rows: RepoIssue[]; failures: RepoFailure[] }> {
  const settled = await Promise.allSettled(repos.map((repo) => githubApi.listIssues(repo, { state: 'open' })));
  const rows: RepoIssue[] = [];
  const failures: RepoFailure[] = [];
  settled.forEach((res, i) => {
    if (res.status === 'fulfilled') res.value.forEach((issue) => rows.push({ repo: repos[i], issue }));
    else failures.push({ repo: repos[i], error: reasonOf(res.reason) });
  });
  return { rows, failures };
}

/** Aggregates open issues across a project's repos; a failing repo is reported, not dropped silently. */
export function useAllRepoIssues(repos: string[], enabled: boolean): AllRepoIssues {
  const [result, setResult] = useState<{ rows: RepoIssue[]; failures: RepoFailure[] }>({ rows: [], failures: [] });
  const [tick, setTick] = useState(0);
  const key = repos.join('|');

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    void loadAcross(repos).then((next) => { if (!cancelled) setResult(next); });
    return () => { cancelled = true; };
  }, [enabled, key, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { ...result, reload };
}
