import React, { useEffect, useState } from 'react';
import type { Project } from '../../core/executionTypes';
import { useFactory } from '../../state/useFactoryStore';
import { AgentsMdGuardrailModal } from './AgentsMdGuardrailModal';
import { RepoChip } from './RepoChip';

export interface ProjectReposPanelProps {
  project: Project | null;
}

export const ProjectReposPanel: React.FC<ProjectReposPanelProps> = ({ project }) => {
  const { state, actions } = useFactory();
  const [repoInput, setRepoInput] = useState('');
  const [guardrailRepo, setGuardrailRepo] = useState<string | null>(null);
  const ghRepos = state.hubSurface?.githubRepos ?? [];
  const selectedRepo = state.hubSurface?.selectedGitHubRepo || project?.repos[0]?.repo || '';

  useEffect(() => {
    if (ghRepos.length === 0 && !state.loading.github) {
      void actions.hubActions?.refreshGitHubRepos();
    }
  }, [ghRepos.length]);

  if (!project) return null;

  const handleAttach = async (e: React.FormEvent) => {
    e.preventDefault();
    const slug = repoInput.trim();
    if (!slug) return;
    const match = ghRepos.find((r) => r.full_name.toLowerCase() === slug.toLowerCase());
    const url = match?.html_url ? `${match.html_url}.git` : `https://github.com/${slug}.git`;
    const ok = await actions.hubActions?.attachRepoToProject(project.id, slug, url);
    if (ok) setRepoInput('');
  };

  return (
    <div className="calm-card" style={{ marginBottom: 18 }} aria-label="Attached project repositories">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: 10 }}>
        <div>
          <strong style={{ fontSize: 14 }}>Attached GitHub Repositories ({project.repos.length})</strong>
          <span style={{ fontSize: 12, color: 'var(--muted)', marginLeft: 8 }}>
            Attach multiple services/repos to work across frontend, backend, and infra under one project.
          </span>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => void actions.hubActions?.refreshGitHubRepos()}>
          Reload repo list ({ghRepos.length} available)
        </button>
      </div>

      <div className="intake-repo-list">
        {project.repos.length === 0 && (
          <span style={{ fontSize: 12.5, color: 'var(--muted)' }}>No repositories attached yet.</span>
        )}
        {project.repos.map((r) => (
          <RepoChip key={r.repo} repo={r} isActive={r.repo === selectedRepo}
            onSelect={() => void actions.hubActions?.refreshGitHubIssues(r.repo, 'open')}
            onEditGuardrails={() => setGuardrailRepo(r.repo)}
            onDetach={() => void actions.studioActions?.removeProjectRepo(project.id, r.repo)} />
        ))}
      </div>

      <form style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }} onSubmit={(e) => void handleAttach(e)}>
        <input
          className="input mono"
          list="calm-installation-repos"
          aria-label="Attach repository (owner/repo)"
          style={{ flex: 1, minWidth: 240 }}
          value={repoInput}
          onChange={(e) => setRepoInput(e.target.value)}
          placeholder="Select or type owner/repo (e.g. your-org/your-repo)…"
        />
        <datalist id="calm-installation-repos">
          {ghRepos.map((gr) => <option key={gr.full_name} value={gr.full_name} />)}
        </datalist>
        <button type="submit" className="btn btn-primary btn-sm" disabled={!repoInput.trim()}>
          + Attach Repo
        </button>
      </form>

      {guardrailRepo && (
        <AgentsMdGuardrailModal repo={guardrailRepo} onClose={() => setGuardrailRepo(null)} />
      )}
    </div>
  );
};
