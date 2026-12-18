import { useEffect, useState } from 'react';
import { githubApi } from '../../api/githubApi';

export interface RepoCatalog {
  workflows: string[];
  branches: string[];
  loading: boolean;
  /** Surfaced to the user: an empty catalog without an error means the repo has none. */
  error: string | null;
}

const EMPTY: RepoCatalog = { workflows: [], branches: [], loading: false, error: null };

/** Loads the real workflow files and branches of a repo so forms offer choices, not guesses. */
export function useRepoCatalog(repo: string): RepoCatalog {
  const [catalog, setCatalog] = useState<RepoCatalog>(EMPTY);

  useEffect(() => {
    if (!repo) { setCatalog(EMPTY); return; }
    let cancelled = false;
    setCatalog({ ...EMPTY, loading: true });
    Promise.all([githubApi.listWorkflows(repo), githubApi.listBranches(repo)])
      .then(([wf, br]) => { if (!cancelled) setCatalog({ workflows: wf.map((w) => w.file), branches: br.map((b) => b.name), loading: false, error: null }); })
      .catch((err: unknown) => { if (!cancelled) setCatalog({ ...EMPTY, error: err instanceof Error ? err.message : String(err) }); });
    return () => { cancelled = true; };
  }, [repo]);

  return catalog;
}
